"""Compare Claude models on the Ridgeway order reader.

Runs every row of ridgeway/test-cases.csv through orders.py on each model named with --models, and checks
each result in code:
  - the order lines match expected_lines exactly: the same SKUs with the same quantities, in any order
  - needs_person matches (yes or no)

Each case appends one line of JSON to runs/compare.jsonl: timestamp, model, case_id, input, output,
input_tokens, output_tokens, seconds and result (PASS or FAIL). A call that fails is a FAIL with no output.

For each model it prints one line per case (the id, PASS or FAIL, and the reason for a FAIL), then a table
with one row per model: cases passed, average cost per order (from prices.csv), average seconds, and the
monthly cost at --volume orders a month.

Usage (from the top of the repository):
    .venv/bin/python week-07/compare.py --models claude-sonnet-5 claude-haiku-5-5
    .venv/bin/python week-07/compare.py --models claude-haiku-5-5 --volume 8000
"""

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import anthropic

import orders

HERE = Path(__file__).resolve().parent
CASES_FILE = HERE / "ridgeway" / "test-cases.csv"
PRICES_FILE = HERE / "prices.csv"
LOG_FILE = HERE / "runs" / "compare.jsonl"


def load_prices() -> dict[str, tuple[float, float]]:
    """Each model's price in dollars per million input tokens and per million output tokens."""
    with PRICES_FILE.open(newline="", encoding="utf-8") as f:
        return {row["model"].strip(): (float(row["input_per_million"]), float(row["output_per_million"]))
                for row in csv.DictReader(f)}


def load_cases() -> list[dict]:
    with CASES_FILE.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def parse_lines(text: str) -> Counter:
    """'CT-16:2|LD-HC:2' as a count of (SKU, quantity) pairs. An empty cell means no lines."""
    pairs = Counter()
    for item in filter(None, (part.strip() for part in text.split("|"))):
        sku, quantity = item.rsplit(":", 1)
        pairs[(sku.strip(), int(quantity))] += 1
    return pairs


def show(pairs: Counter) -> str:
    return ", ".join(f"{sku}:{qty}" for (sku, qty), n in sorted(pairs.items()) for _ in range(n)) or "none"


def check(case: dict, reply: dict) -> list[str]:
    """The reasons a reply fails its case. An empty list means it passes."""
    reasons = []
    expected = parse_lines(case["expected_lines"])
    got = Counter((line["sku"], line["quantity"]) for line in reply["lines"])
    if got != expected:
        reasons.append(f"lines were {show(got)}, expected {show(expected)}")
    expected_person = case["needs_person"].strip().lower() == "yes"
    if reply["needs_person"] != expected_person:
        reasons.append(f"needs_person was {str(reply['needs_person']).lower()}, "
                       f"expected {str(expected_person).lower()}")
    return reasons


def cost(prices: tuple[float, float], input_tokens: int, output_tokens: int) -> float:
    per_in, per_out = prices
    return input_tokens * per_in / 1_000_000 + output_tokens * per_out / 1_000_000


def run_model(client, model: str, cases: list[dict], log) -> list[dict]:
    """Run every case on one model, print one line per case, log each, and return the records."""
    print(f"\n{model}")
    records = []
    for case in cases:
        record = {"timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "model": model,
                  "case_id": case["id"],
                  "input": {"from": case["from"], "email": case["email"]},
                  "output": None, "input_tokens": None, "output_tokens": None, "seconds": None}
        try:
            reply, stats = orders.read_order(client, case["from"], case["email"], model)
            record.update(output=reply, input_tokens=stats["input_tokens"],
                          output_tokens=stats["output_tokens"], seconds=round(stats["seconds"], 2))
            reasons = check(case, reply)
        except orders.Fail as e:
            reasons = [f"error: {e}"]
        except anthropic.APIError as e:
            reasons = [f"API error: {getattr(e, 'message', e)}"]
        record["result"] = "FAIL" if reasons else "PASS"
        log.write(json.dumps(record, ensure_ascii=False) + "\n")
        log.flush()
        print(f"{case['id']} {record['result']}" + (f": {'; '.join(reasons)}" if reasons else ""))
        records.append(record)
    return records


def summary_row(model: str, records: list[dict], prices: tuple[float, float], volume: int) -> list[str]:
    passed = sum(r["result"] == "PASS" for r in records)
    called = [r for r in records if r["input_tokens"] is not None]
    if not called:
        return [model, f"{passed} of {len(records)}", "n/a", "n/a", "n/a"]
    avg_cost = sum(cost(prices, r["input_tokens"], r["output_tokens"]) for r in called) / len(called)
    avg_seconds = sum(r["seconds"] for r in called) / len(called)
    return [model, f"{passed} of {len(records)}", f"${avg_cost:.5f}", f"{avg_seconds:.1f}",
            f"${avg_cost * volume:,.2f}"]


def print_table(rows: list[list[str]], volume: int) -> None:
    header = ["Model", "Passed", "Avg cost per order", "Avg seconds", f"Monthly cost ({volume:,} orders)"]
    widths = [max(len(row[i]) for row in [header, *rows]) for i in range(len(header))]
    print()
    for row in [header, ["-" * w for w in widths], *rows]:
        print("  ".join(cell.ljust(w) if i == 0 else cell.rjust(w) for i, (cell, w) in enumerate(zip(row, widths))))


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare Claude models on the Ridgeway test cases.")
    parser.add_argument("--models", nargs="+", required=True, help="One or more model names from prices.csv.")
    parser.add_argument("--volume", type=int, default=6000, help="Orders a month (default 6000).")
    args = parser.parse_args()
    if args.volume < 0:
        parser.error("--volume can't be negative.")
    prices = load_prices()
    if missing := [m for m in args.models if m not in prices]:
        parser.error(f"no price in prices.csv for: {', '.join(missing)}")
    cases = load_cases()
    try:
        client = orders.load_client()
    except orders.Fail as e:
        sys.exit(f"Error: {e}")

    LOG_FILE.parent.mkdir(exist_ok=True)
    rows = []
    with LOG_FILE.open("a", encoding="utf-8") as log:
        for model in args.models:
            records = run_model(client, model, cases, log)
            rows.append(summary_row(model, records, prices[model], args.volume))
    print_table(rows, args.volume)


if __name__ == "__main__":
    main()
