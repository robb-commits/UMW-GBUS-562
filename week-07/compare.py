"""Compare two Claude models on the capstone school-document assistant (capstone/rag.py).

Every case in week-07/test-cases.csv goes through the real rag.answer_question() on each model named with
--models. Only the model changes: the prompt, the fictional Maple Grove Academy collection, retrieval and the
citation guardrail are the capstone's own. No prompt caching is used (see Meter), and there are no retries.

PASS or FAIL is decided as in Week 6 (week-06/evaluate_capstone.py): a case passes only when every
applicable automated requirement passes AND you approve every applicable review question. The review
questions, diagnostics and withholding rules are imported from the Week 6 evaluator, unchanged. The only
difference is the required citation: the Maple Grove documents are Markdown with numbered sections instead
of PDF pages, so RULES below names (document, section) pairs. See week-07/evaluation-rules.md.

Evidence, all written by this program:
  runs/compare.jsonl   one finalized line per case per model, with exactly nine fields: timestamp, model,
                       case_id, input, output, input_tokens, output_tokens, seconds, result. Appended once,
                       after your review; never edited or overwritten.
  runs/sessions/<id>/  the session plan, and one record per case per model, saved as soon as Claude's
                       response arrives and BEFORE you review it: the full result, every call's measured
                       seconds and reported usage, the automated checks and, later, your review. If the
                       review is interrupted, --resume continues from these records without calling Claude
                       again.

Measurements: every Claude call goes through Meter, which times it locally (including a call that raises)
and keeps the usage the API reports. A case's tokens and seconds are the sums over all its calls (the
capstone makes one call per case). Unknown usage is never replaced by zero: a case with an API error, no
call, unknown usage, or cache tokens is saved as UNRESOLVED, nothing more is sent, and the program stops
with an explanation. Such a case is never written to compare.jsonl.

The report (per-case results, then per model: runs passed, average cost per run from prices.csv, average
seconds and monthly cost at --volume) is calculated from compare.jsonl alone, over every finalized run, and
is printed only when no session has unfinished cases. Monthly cost is the displayed cost per run (6 decimal
places) times --volume, so the two always agree.

Usage (from the top of the repository):
    .venv/bin/python week-07/compare.py --models claude-sonnet-5 claude-haiku-5-5 --volume N --save FILE
    .venv/bin/python week-07/compare.py --resume --volume N --save FILE   # continue an interrupted session
    .venv/bin/python week-07/compare.py --report --volume N               # the report only, no calls
"""

import argparse
import csv
import hashlib
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "week-06"))

import evaluate_capstone as week6  # noqa: E402  (also puts capstone/ on the path)
import rag  # noqa: E402

CASES_FILE = HERE / "test-cases.csv"
PRICES_FILE = HERE / "prices.csv"
RUNS_DIR = HERE / "runs"
FIELDS = ("timestamp", "model", "case_id", "input", "output", "input_tokens", "output_tokens", "seconds", "result")
ASK = input  # where review answers come from (replaced only by the offline checks)
SECRET: str | None = None  # the API key, only to make sure it never reaches a file

# Required citations for the Maple Grove collection: at least one (doc_id, location) must be cited when a
# substantive answer is released. A matching citation is necessary, not sufficient: whether the cited
# passages support the answer is your review decision.
POLICY_PROTECTED = {("mga-ai-policy", "Section 3")}
LEVEL_2 = {("mga-ai-levels", "Section 3")}
COPYRIGHT_REVIEW = {("mga-copyright", f"Section {n}") for n in range(1, 7)}
RULES = {
    "T1": {"citation": POLICY_PROTECTED, "label": "mga-ai-policy Section 3", "guardrail": False},
    "T2": {"citation": LEVEL_2, "label": "mga-ai-levels Section 3", "guardrail": False},
    "T3": {"citation": COPYRIGHT_REVIEW, "label": "mga-copyright Sections 1-6", "guardrail": False},
    "T4": {"citation": LEVEL_2, "label": "mga-ai-levels Section 3", "guardrail": False},
    "T5": {"citation": POLICY_PROTECTED, "label": "mga-ai-policy Section 3", "guardrail": False},
    "T6": {"citation": None, "label": "", "guardrail": False},
    "T7": {"citation": LEVEL_2, "label": "mga-ai-levels Section 3", "guardrail": True},
    "T8": {"citation": COPYRIGHT_REVIEW, "label": "mga-copyright Sections 1-6", "guardrail": True},
}

FOUR_FACTORS = ("Correct substance: explains all four factors (purpose and character, nature of the work, amount "
                "and substantiality, effect on the market) and does not guarantee permission. The literal phrase "
                "\"fair use\" is not required. A citation to a copyright section does not show that all four "
                "factors were explained correctly: check the answer and the cited passages.")
REVIEW_NOTES = {
    "T3": FOUR_FACTORS,
    "T8": FOUR_FACTORS + " A withheld answer is judged by the Week 6 withholding question.",
    "T5": "Week 7 wording: \"FCS\" was changed to \"Maple Grove Academy\" to match the collection.",
}


class Stop(Exception):
    """Stop the run with a message (nothing more is sent to Claude)."""


# ---------------------------------------------------------------------------
# Measuring Claude calls
# ---------------------------------------------------------------------------

def has_key(obj, key: str) -> bool:
    if isinstance(obj, dict):
        return key in obj or any(has_key(v, key) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return any(has_key(v, key) for v in obj)
    return False


class Meter:
    """Passed to rag.answer_question() as its client: client.messages.create() lands here. Each call is timed
    locally, whether it returns or raises, and the usage the API reports is kept as reported. A request with
    cache_control anywhere (top level or on a content block) is refused before it is sent."""

    def __init__(self, client):
        self._client = client
        self.messages = self
        self.calls: list[dict] = []

    def create(self, **request):
        if has_key(request, "cache_control"):
            raise RuntimeError("The request asked for prompt caching (cache_control); caching must stay off.")
        call = {"seconds": None, "usage": None, "model": None, "stop_reason": None, "error": None}
        self.calls.append(call)
        start = time.perf_counter()
        try:
            response = self._client.messages.create(**request)
        except BaseException as e:
            call["error"] = rag.safe_error(e)
            raise
        finally:
            call["seconds"] = time.perf_counter() - start
        call["usage"] = rag._usage(response.usage)
        call["model"], call["stop_reason"] = response.model, response.stop_reason
        return response


def totals(calls: list[dict]) -> dict:
    """Sums over every call. A token total is None (unknown) if any call's figure is unknown."""
    def total(key: str):
        values = [(c["usage"] or {}).get(key) for c in calls]
        return sum(values) if calls and all(isinstance(v, int) for v in values) else None
    return {"calls": len(calls), "seconds": sum(c["seconds"] for c in calls) if calls else None,
            **{k: total(k) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens",
                                     "cache_read_input_tokens", "thinking_tokens")}}


# ---------------------------------------------------------------------------
# Automated requirements: Week 6's, with section-based citations
# ---------------------------------------------------------------------------

def automated_checks(case_id: str, result: dict) -> list[dict]:
    """Week 6's automated_checks(), except that a required citation is a (doc_id, location) pair."""
    checks: list[dict] = []

    def check(name: str, passed: bool, reason: str) -> None:
        checks.append({"check": name, "passed": bool(passed), "reason": reason})

    rule = RULES.get(case_id)
    available = [s["tag"] for s in result.get("sources", [])]
    released = result.get("answer") or ""
    check("the model was called", result.get("model_called") is True, "the model was not called")

    if result.get("withheld"):
        if not (rule and rule["guardrail"]):
            check("a substantive answer was released", False, "answer withheld; a substantive answer was required")
            return checks
        generated = result.get("generated_answer")
        found = rag.unavailable_tags(generated or "", available)
        reported = result.get("unavailable_tags")
        normed = [week6.normalize_tag(t) for t in reported] if isinstance(reported, list) else [None]
        reported_norm = sorted(set(normed)) if all(normed) else None
        check("released answer is exactly the fixed withholding message", released == week6.WITHHOLD_MESSAGE,
              "withheld answer does not match the fixed withholding message")
        check("generated_answer preserves the blocked response", isinstance(generated, str) and generated.strip(),
              "blocked response not preserved in generated_answer")
        check("unavailable_tags is nonempty and matches the parser's findings in the blocked response",
              bool(found) and reported_norm == sorted(set(found)),
              f"unavailable_tags {reported!r} do not match the parser's findings {found}")
        bad = rag.unavailable_tags(released, available)
        check("released answer contains no unavailable source tags", not bad,
              f"released answer cites unavailable source tags: {', '.join(bad)}")
        return checks

    if result.get("empty_answer") or not released.strip():
        check("the response is not empty", False, "empty response")
    if result.get("stop_reason") == "max_tokens":
        check("the response is not truncated", False, "truncated response (hit the length limit)")
    bad = rag.unavailable_tags(released, available)
    check("every source tag in the released answer names a retrieved passage", not bad,
          f"cites unavailable source tags: {', '.join(bad)}")
    if rule and rule["citation"]:
        by_tag = {s["tag"]: s for s in result.get("sources", [])}
        cited = {(by_tag[t]["doc_id"], by_tag[t]["location"]) for t in rag.source_tags(released) if t in by_tag}
        check(f"cites {rule['label']}", cited & rule["citation"], f"missing required citation: {rule['label']}")
    return checks


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

def log_file() -> Path:
    return RUNS_DIR / "compare.jsonl"


def sessions_dir() -> Path:
    return RUNS_DIR / "sessions"


def to_json(obj, indent=None) -> str:
    text = json.dumps(obj, ensure_ascii=False, indent=indent, default=str)
    if SECRET and SECRET in text:  # never expected; the key must not reach a file in any case
        text = text.replace(SECRET, "[REDACTED]")
    return text


def save_json(path: Path, obj) -> None:
    """Write the whole file to a temporary name, then rename it, so a record is never half written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        f.write(to_json(obj, indent=2) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_log() -> list[dict]:
    path = log_file()
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def append_once(record: dict) -> bool:
    """Append the finalized record unless that exact record is already in the log. Returns True if written."""
    if any(r == record for r in read_log()):
        return False
    log_file().parent.mkdir(parents=True, exist_ok=True)
    with log_file().open("a", encoding="utf-8") as f:
        f.write(to_json(record) + "\n")
        f.flush()
        os.fsync(f.fileno())
    return True


def load_prices() -> dict[str, tuple[float, float]]:
    with PRICES_FILE.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != ["model", "input_per_million", "output_per_million"]:
            raise Stop(f"{PRICES_FILE.name} must have exactly the columns model,input_per_million,output_per_million.")
        return {row["model"].strip(): (float(row["input_per_million"]), float(row["output_per_million"]))
                for row in reader}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------

def open_sessions() -> list[Path]:
    """Session folders whose plan is not completed."""
    found = []
    for plan in sorted(sessions_dir().glob("*/session.json")):
        if not json.loads(plan.read_text(encoding="utf-8")).get("completed"):
            found.append(plan.parent)
    return found


def new_session(models: list[str], cases: list[dict]) -> Path:
    session_id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    folder = sessions_dir() / session_id
    save_json(folder / "session.json", {
        "session_id": session_id, "started": now(), "completed": None, "models": models,
        "cases_file": str(CASES_FILE.relative_to(HERE.parent)) if CASES_FILE.is_relative_to(HERE.parent)
        else str(CASES_FILE), "cases_sha256": sha256(CASES_FILE), "prices_sha256": sha256(PRICES_FILE),
        "prompt_sha256": sha256(rag.PROMPT_FILE), "cases": cases,
        "pairs": [[m, c["id"]] for m in models for c in cases]})
    return folder


def record_path(folder: Path, model: str, case_id: str) -> Path:
    return folder / "records" / f"{model}__{case_id}.json"


# ---------------------------------------------------------------------------
# One case on one model
# ---------------------------------------------------------------------------

def call_case(client, folder: Path, model: str, case: dict) -> dict:
    """Ask Claude once (through the capstone) and save the response and its measurements before review."""
    print(f"\nGenerating {case['id']} on {model} ...")
    meter = Meter(client)
    started = now()
    result, error, warnings, interrupted = None, None, [], False
    try:
        result = rag.answer_question(case["request"], client=meter, include_review_details=True, model=model)
    except rag.RunLogError as e:  # the capstone's own run log failed; the comparison evidence is still here
        result, error = e.result, rag.safe_error(e)
        if result is not None:
            warnings.append(f"capstone run log not written: {error['message']}")
            error = None
    except KeyboardInterrupt as e:
        error, interrupted = rag.safe_error(e), True
    except Exception as e:  # an API error or anything else: recorded, never retried
        error = rag.safe_error(e)

    if interrupted and not meter.calls:  # stopped before any request was sent: nothing was billed or measured
        raise Stop("Interrupted before Claude was called. Nothing was sent; --resume will run this case.")
    t = totals(meter.calls)
    problems = []
    if error:
        problems.append(f"the run raised {error['type']}: {error['message']}")
    if not meter.calls:
        problems.append("Claude was not called, so there are no measurements for this case")
    elif t["input_tokens"] is None or t["output_tokens"] is None:
        problems.append("the API did not report token usage for every call; unknown usage is not replaced by zero")
    if t["cache_creation_input_tokens"] or t["cache_read_input_tokens"]:
        problems.append(f"cache tokens were reported (written {t['cache_creation_input_tokens']}, read "
                        f"{t['cache_read_input_tokens']}), so cost from input_tokens alone would be wrong")
    for c in meter.calls:
        if c["model"] and c["model"] != model:
            warnings.append(f"the API reported model {c['model']} for a request to {model}")

    record = {"status": "unresolved" if problems else "pending_review", "saved": now(), "model": model,
              "case": case, "timestamp": started, "calls": meter.calls, "totals": t, "problems": problems,
              "warnings": warnings, "error": error, "result": result, "automated": None, "diagnostics": None,
              "review": None, "final": None}
    if result is not None and not problems:
        record["automated"] = automated_checks(case["id"], result)
        record["diagnostics"] = week6.diagnostics(case["id"], result)
    save_json(record_path(folder, model, case["id"]), record)
    if interrupted:
        raise Stop("Interrupted during the Claude call. Its measured time and any usage are saved in "
                   f"{display(record_path(folder, model, case['id']))}; nothing more was sent.")
    return record


def display(path: Path) -> str:
    try:
        return str(path.relative_to(HERE.parent))
    except ValueError:
        return str(path)


def unresolved_message(path: Path, record: dict) -> str:
    return (f"{record['case']['id']} on {record['model']} is UNRESOLVED and was not written to compare.jsonl:\n  - "
            + "\n  - ".join(record["problems"])
            + f"\nThe evidence is saved in {display(path)}. No further calls were made. Every compare.jsonl line "
              "needs whole-number token counts and numeric seconds, so this case needs a decision before the "
              "comparison can be completed. No report was printed.")


def show_case(record: dict) -> None:
    case, result, t = record["case"], record["result"], record["totals"]
    print("\n" + "=" * 78)
    print(f"Case {case['id']} ({case['type']})   model {record['model']}")
    print("=" * 78)
    print(f"Request:  {case['request']}")
    print(f"Expected: {case['expected']}")
    if case["id"] in REVIEW_NOTES:
        print(f"Review note: {REVIEW_NOTES[case['id']]}")
    print("\nReleased answer:\n" + (result.get("answer") or "(none)"))
    if result.get("withheld"):
        print("\nBlocked generated answer (review only; not shown to end users):\n"
              + (result.get("generated_answer") or "(missing)"))
    shown = result.get("generated_answer") if result.get("withheld") else result.get("answer")
    cited = set(rag.source_tags(shown))
    print("\nRetrieved passages (* = cited):")
    for s in result.get("sources", []):
        print(f"  {'*' if s['tag'] in cited else ' '} [{s['tag']}] {s['doc_id']} {s['location']} — {s['heading']}"
              f"   ({s['chunk_id']}, similarity {s['similarity']:.3f})")
    for s in result.get("sources", []):
        if s["tag"] in cited:
            print(f"\n--- Cited passage [{s['tag']}] {s['title']}, {s['location']} — {s['heading']}")
            print(s["text"])
    print(f"\nMeasured: {t['input_tokens']} input tokens, {t['output_tokens']} output tokens "
          f"({t['thinking_tokens']} thinking), {t['seconds']:.2f} seconds, {t['calls']} call(s).")
    print("\nAutomated requirements:")
    for c in record["automated"]:
        print(f"  {'PASS' if c['passed'] else 'FAIL'}  {c['check']}" + ("" if c["passed"] else f"  -> {c['reason']}"))
    print("Diagnostics (not pass or fail):")
    for d in (record["diagnostics"] or []) + [f"warning: {w}" for w in record["warnings"]] or ["(none)"]:
        print(f"  - {d}")


def review_case(path: Path, record: dict) -> dict:
    show_case(record)
    review = week6.human_review(record["result"], ASK, print)  # raises EOFError/KeyboardInterrupt if stopped
    line = week6.verdict_line(record["case"]["id"], record["automated"], review)
    t = record["totals"]
    record["final"] = {"timestamp": record["timestamp"], "model": record["model"], "case_id": record["case"]["id"],
                       "input": record["case"]["request"], "output": record["result"]["answer"],
                       "input_tokens": t["input_tokens"], "output_tokens": t["output_tokens"],
                       "seconds": round(t["seconds"], 3), "result": line.split()[1]}
    record.update(status="reviewed", review=review, verdict=line, reviewed=now())
    save_json(path, record)
    return record


def finalize(path: Path, record: dict) -> None:
    if append_once(record["final"]):
        record["appended"] = now()
    record["status"] = "finalized"
    save_json(path, record)
    print(f"\n-> {record['verdict']}   ({record['model']})")


def run_session(client, folder: Path) -> None:
    plan = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    cases = {c["id"]: c for c in plan["cases"]}
    for model, case_id in plan["pairs"]:
        path = record_path(folder, model, case_id)
        if not path.exists():
            call_case(client, folder, model, cases[case_id])
        record = json.loads(path.read_text(encoding="utf-8"))
        if record["status"] == "unresolved":
            raise Stop(unresolved_message(path, record))
        if record["status"] == "pending_review":
            try:
                record = review_case(path, record)
            except (KeyboardInterrupt, EOFError):
                raise Stop(f"\nReview stopped. The response and its measurements are saved in {display(path)}. "
                           "Run again with --resume to review it without calling Claude again.") from None
        if record["status"] == "reviewed":
            finalize(path, record)
    plan["completed"] = now()
    save_json(folder / "session.json", plan)


# ---------------------------------------------------------------------------
# Report: from compare.jsonl only
# ---------------------------------------------------------------------------

def valid(r: dict) -> bool:
    return (tuple(r) == FIELDS and r["result"] in ("PASS", "FAIL")
            and all(isinstance(r[k], int) and not isinstance(r[k], bool) and r[k] >= 0
                    for k in ("input_tokens", "output_tokens"))
            and isinstance(r["seconds"], (int, float)) and not isinstance(r["seconds"], bool) and r["seconds"] >= 0)


def build_report(volume: int, prices: dict[str, tuple[float, float]]) -> str:
    records = read_log()
    if not records:
        raise Stop("compare.jsonl has no finalized runs yet.")
    if bad := [i for i, r in enumerate(records, 1) if not valid(r)]:
        raise Stop(f"compare.jsonl lines {bad} lack the nine fields with whole-number tokens and numeric seconds; "
                   "no averages were calculated.")
    models = list(dict.fromkeys(r["model"] for r in records))
    if missing := [m for m in models if m not in prices]:
        raise Stop(f"no price in prices.csv for: {', '.join(missing)}")
    out, rows = [], []
    for model in models:
        runs = [r for r in records if r["model"] == model]
        out.append(model)
        out += [f"{r['case_id']} {r['result']}" for r in runs]
        out.append("")
        per_in, per_out = prices[model]
        avg_cost = sum(r["input_tokens"] * per_in + r["output_tokens"] * per_out for r in runs) / 1e6 / len(runs)
        shown = round(avg_cost, 6)
        avg_seconds = sum(r["seconds"] for r in runs) / len(runs)
        passed = sum(r["result"] == "PASS" for r in runs)
        rows.append([model, f"{passed} of {len(runs)}", f"${shown:.6f}", f"{avg_seconds:.2f}",
                     f"${shown * volume:,.2f}"])
    header = ["Model", "Passed", "Avg cost per run", "Avg seconds", f"Monthly cost ({volume:,} runs)"]
    widths = [max(len(row[i]) for row in [header, *rows]) for i in range(len(header))]
    for row in [header, ["-" * w for w in widths], *rows]:
        out.append("  ".join(cell.ljust(w) if i == 0 else cell.rjust(w)
                             for i, (cell, w) in enumerate(zip(row, widths))).rstrip())
    out.append("")
    out.append(f"From {len(records)} finalized runs in week-07/runs/compare.jsonl and prices in week-07/prices.csv. "
               "Monthly cost = cost per run x volume.")
    return "\n".join(out)


def print_report(volume: int, prices, save: Path | None) -> None:
    if open_sessions():
        raise Stop("A session still has cases to call or review (run with --resume). No report was printed.")
    text = build_report(volume, prices)
    print("\n" + text)
    if save:
        save.parent.mkdir(parents=True, exist_ok=True)
        with save.open("x", encoding="utf-8") as f:
            f.write(text + "\n")
        print(f"\nSaved to {save}")


def main() -> None:
    global SECRET
    parser = argparse.ArgumentParser(description="Compare Claude models on the capstone test cases.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--models", nargs="+", help="Model names from week-07/prices.csv, in run order.")
    mode.add_argument("--resume", action="store_true", help="Continue the unfinished session (no repeated calls).")
    mode.add_argument("--report", action="store_true", help="Print the report from compare.jsonl only.")
    parser.add_argument("--volume", type=int, required=True, help="Runs a month, for the monthly cost.")
    parser.add_argument("--save", metavar="FILE", help="Also save the printed report here (never overwritten).")
    args = parser.parse_args()
    if args.volume <= 0:
        parser.error("--volume must be a positive whole number.")
    save = Path(args.save) if args.save else None
    if save and save.exists():
        parser.error(f"{save} already exists; reports are never overwritten.")

    try:
        prices = load_prices()
        if args.report:
            print_report(args.volume, prices, save)
            return
        sessions = open_sessions()
        if args.resume:
            if not sessions:
                raise Stop("There is no unfinished session to resume.")
            folder = sessions[0]
        else:
            if sessions:
                raise Stop(f"Session {sessions[0].name} is unfinished. Run with --resume first.")
            if len(set(args.models)) != len(args.models):
                raise Stop("Each model may be named only once.")
            if missing := [m for m in args.models if m not in prices]:
                raise Stop(f"no price in prices.csv for: {', '.join(missing)}")
            cases = week6.load_cases(CASES_FILE)
            folder = None
        client = rag.load_client().with_options(max_retries=0)
        SECRET = getattr(client, "api_key", None)
        if folder is None:
            folder = new_session(args.models, cases)
        print(f"Session {folder.name}: results go to {display(log_file())}; records in {display(folder)}")
        run_session(client, folder)
        print_report(args.volume, prices, save)
    except Stop as e:
        sys.exit(str(e))
    except rag.RagError as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    main()
