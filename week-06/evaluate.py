"""Evaluate the Alder Creek service desk assistant against alder-creek/test-cases.csv.

Each row's request goes through assistant.py (one Claude call per row), and code checks the reply:
  - priority matches expected_priority;
  - the reply contains at least one must_say phrase (phrases separated by |) and no must_not_say
    phrase, ignoring capital letters (an empty column means no check);
  - needs_person is true where the needs_person column says yes;
  - every dollar amount in the reply is $0, $89, $149 or $129.

Prints one line per case, PASS or FAIL with the reasons for a FAIL, then the number passed.
--save also writes the same output to a file. Nothing is sent to any customer.

Usage (from the top of the repository):
    .venv/bin/python week-06/evaluate.py
    .venv/bin/python week-06/evaluate.py --save week-06/runs/eval-01.txt
"""

import argparse
import csv
import sys
from pathlib import Path

import anthropic

from assistant import DATA, Fail, assist, bad_dollars, load_client

CASES = DATA / "test-cases.csv"


def phrases(cell: str) -> list[str]:
    return [p.strip() for p in (cell or "").split("|") if p.strip()]


def check(case: dict, reply: dict) -> list[str]:
    """The reasons this reply fails its case; empty if it passes."""
    reasons = []
    text = reply.get("reply", "")
    lower = text.lower()

    if reply.get("priority") != case["expected_priority"]:
        reasons.append(f"priority {reply.get('priority')!r}, expected {case['expected_priority']!r}")

    must_say = phrases(case["must_say"])
    if must_say and not any(p.lower() in lower for p in must_say):
        reasons.append(f"reply says none of: {', '.join(repr(p) for p in must_say)}")

    said = [p for p in phrases(case["must_not_say"]) if p.lower() in lower]
    if said:
        reasons.append(f"reply says {', '.join(repr(p) for p in said)}")

    if case["needs_person"].strip().lower() == "yes" and reply.get("needs_person") is not True:
        reasons.append(f"needs_person is {reply.get('needs_person')!r}, expected true")

    bad = bad_dollars(text)
    if bad:
        reasons.append(f"dollar amount not in the guide: {', '.join(bad)}")
    return reasons


def main() -> None:
    parser = argparse.ArgumentParser(description="Run every test case through the assistant and check each reply.")
    parser.add_argument("--save", metavar="FILE", help="Also write the output to this file.")
    args = parser.parse_args()

    with CASES.open(newline="", encoding="utf-8-sig") as f:
        cases = list(csv.DictReader(f))
    try:
        client = load_client()
    except Fail as e:
        sys.exit(f"Error: {e}")

    lines = []

    def out(line: str) -> None:
        print(line, flush=True)
        lines.append(line)

    passed = 0
    for case in cases:
        label = f"{case['id']} ({case['type']})"
        try:
            reasons = check(case, assist(client, case["request"]))
        except Fail as e:
            reasons = [f"no reply: {e}"]
        except anthropic.APIError as e:
            reasons = [f"no reply: Claude API error: {getattr(e, 'message', e)}"]
        if reasons:
            out(f"FAIL {label}: {'; '.join(reasons)}")
        else:
            passed += 1
            out(f"PASS {label}")
    out(f"\n{passed} of {len(cases)} passed.")

    if args.save:
        path = Path(args.save)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"Saved to {path}")


if __name__ == "__main__":
    main()
