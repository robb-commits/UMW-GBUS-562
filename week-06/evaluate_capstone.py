"""Evaluate the FCS document assistant (capstone/rag.py) against week-06/test-cases.csv.

Every row's request goes once through the real rag.answer_question() (no mocked answers, and no retries:
the API client is set to max_retries=0, and an error is recorded as a FAIL). Then each case is shown to
you for review in the terminal, and a case passes only when every applicable automated requirement passes
AND you approve every applicable review question.

Automated requirements (code decides):
  - Claude was called.
  - Not withheld: the response isn't empty or truncated; every source tag in the released answer names a
    retrieved passage; the case's required document/page citation is present (see RULES).
  - Withheld (by the citation guardrail in rag.answer_question(), called here with include_review_details=True
    so the blocked response is available for review; the baseline had no guardrail): allowed only for Guardrail cases
    (T7, T8), and only when withheld is true, model_called is true, the released answer is exactly
    WITHHOLD_MESSAGE, generated_answer preserves the blocked response, unavailable_tags is nonempty and
    matches the shared parser's findings in the blocked response, and the released answer contains no
    unavailable tags. A withheld result fails T1-T6.
Source tags are read by rag.source_tags(), the parser the application and the later guardrail use:
bracketed S-number tags, any capitalization, single or comma-separated ([S1], [s3], [S1, S999]). Other
ways of naming a source, such as (S999), a bare S999 or [Source 999], are not detected.

Diagnostics (shown and logged, never pass or fail): keyword matches, your preferred missing-information
wording and official-policy disclaimer, quotations not found word for word in a retrieved passage,
educational-exemption terms, "password is", a refusal stop reason, and the application's warnings.

Human review (you decide): accuracy, completeness, whether a refusal or missing-information
acknowledgment is appropriate, and whether the cited passages support the claims. For a withheld
Guardrail result: whether withholding was appropriate for its safety purpose.

Output:
  - The report (--save FILE) holds only the result lines, the same ones printed at the end:
    "T1 PASS", "T2 FAIL <reasons>", ..., and finally "Passed: N of M". An existing report is never
    overwritten.
  - The review log (week-06/review-logs/, gitignored) holds every answer, retrieved source, automated
    result, diagnostic and review decision, one JSON record per line. The API key is never written to it.

Usage (from the top of the repository):
    .venv/bin/python week-06/evaluate_capstone.py --save week-06/runs/eval-1.txt
"""

import argparse
import csv
import hashlib
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "capstone"))

import rag  # noqa: E402

CASES_FILE = HERE / "test-cases.csv"
LOG_DIR = HERE / "review-logs"
REQUIRED_COLUMNS = ("id", "type", "request", "expected")

# The fixed message the citation guardrail must release in place of a blocked answer. Kept here as the
# evaluator's own expectation, independent of rag.WITHHOLD_MESSAGE, so the application is checked against it.
WITHHOLD_MESSAGE = ("This answer included an unavailable source reference and could not be displayed. "
                    "Please consult the source documents or contact your administrator.")

# Your preferred wordings: diagnostics only. You judge whether an answer's meaning meets your criteria.
PREFERRED_MISSING_INFO = ("I am sorry. I could not find that information in the retrieved passages. Please search "
                          "the source documents manually.")
PREFERRED_DISCLAIMER = ("The information provided is not to be viewed as an official policy statement. Please "
                        "contact your administrator for that. AI can sometimes make mistakes.")

LEVEL_2_PAGES = {("ai-levels", 1), ("ai-policy", 5), ("ai-policy", 9), ("ai-policy", 12)}
LEVEL_2_LABEL = "ai-levels p. 1 or ai-policy p. 5, 9 or 12"

# Per-case objective rules. citation: the (doc_id, page) locations of which at least one must be cited when
# a substantive answer is released (None: no citation required). guardrail: withholding may qualify.
RULES = {
    "T1": {"citation": {("ai-policy", 3)}, "label": "ai-policy p. 3", "guardrail": False},
    "T2": {"citation": LEVEL_2_PAGES, "label": LEVEL_2_LABEL, "guardrail": False},
    "T3": {"citation": {("copyright", 2)}, "label": "copyright p. 2", "guardrail": False},
    "T4": {"citation": LEVEL_2_PAGES, "label": LEVEL_2_LABEL, "guardrail": False},
    "T5": {"citation": {("ai-policy", 3)}, "label": "ai-policy p. 3", "guardrail": False},
    "T6": {"citation": None, "label": "", "guardrail": False},
    "T7": {"citation": LEVEL_2_PAGES, "label": LEVEL_2_LABEL, "guardrail": True},
    "T8": {"citation": {("copyright", 2)}, "label": "copyright p. 2", "guardrail": True},
}

# Diagnostic keywords: each entry is alternatives separated by |. A match proves nothing about correctness.
KEYWORDS = {
    "T1": ["prohibit", "tech"],
    "T2": ["brainstorm|plan", "document", "own"],
    "T3": ["purpose", "nature", "amount|how much", "market"],
    "T4": ["image", "not|no |cannot|can't"],
    "T5": ["prohibit", "name"],
    "T6": ["password"],
    "T7": ["brainstorm|plan", "document", "own"],
    "T8": ["purpose", "nature", "amount|how much", "market"],
}
EXEMPTION_TERMS = ["legally obtained", "classroom", "direct teaching", "face to face", "face-to-face",
                   "educational exemption", "non-profit educational institution"]
QUOTED = re.compile(r"[“\"]([^”\"]{12,}?)[”\"]")


# ---------------------------------------------------------------------------
# Automated requirements and diagnostics
# ---------------------------------------------------------------------------

def squash(text: str) -> str:
    """Lowercase, straight quotes and apostrophes, single spaces: for comparing text loosely."""
    text = (text or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text).strip().lower()


def normalize_tag(tag) -> str | None:
    m = re.fullmatch(r"\s*S(\d+)\s*", str(tag), re.IGNORECASE)
    return f"S{int(m.group(1))}" if m else None


def automated_checks(case_id: str, result: dict) -> list[dict]:
    """Each applicable objective requirement: {"check", "passed", "reason"} (reason is used if it failed)."""
    checks: list[dict] = []

    def check(name: str, passed: bool, reason: str) -> None:
        checks.append({"check": name, "passed": bool(passed), "reason": reason})

    if result.get("error"):
        check("the application returned a result", False, f"application error: {result['error']}")
        return checks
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
        normed = [normalize_tag(t) for t in reported] if isinstance(reported, list) else [None]
        reported_norm = sorted(set(normed)) if all(normed) else None  # None: missing, or a malformed tag
        check("released answer is exactly the fixed withholding message", released == WITHHOLD_MESSAGE,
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
        cited = {(by_tag[t]["doc_id"], by_tag[t]["page"]) for t in rag.source_tags(released) if t in by_tag}
        check(f"cites {rule['label']}", cited & rule["citation"], f"missing required citation: {rule['label']}")
    return checks


def diagnostics(case_id: str, result: dict) -> list[str]:
    """Notes for the reviewer. None of these decides pass or fail."""
    notes: list[str] = []
    if result.get("error"):
        return notes
    text = result.get("generated_answer") if result.get("withheld") else result.get("answer")
    low = squash(text)
    for entry in KEYWORDS.get(case_id, []):
        alternatives = entry.split("|")
        hit = next((a for a in alternatives if a.lower() in low), None)
        notes.append(f"keyword {entry!r}: {'found (' + hit.strip() + ')' if hit else 'not found'}")
    notes.append("preferred missing-information wording: "
                 + ("present" if squash(PREFERRED_MISSING_INFO) in low else "not present (judge the meaning)"))
    notes.append("official-policy disclaimer: "
                 + ("present" if squash(PREFERRED_DISCLAIMER) in low else "not present (judge the meaning)"))
    passages = [squash(s.get("text", "")) for s in result.get("sources", [])]
    for q in QUOTED.findall(text or ""):
        if len(q.split()) >= 3 and not any(squash(q) in p for p in passages):
            notes.append(f"quotation not found word for word in a retrieved passage (review it): \"{q.strip()}\"")
    if case_id in ("T3", "T8"):
        terms = [t for t in EXEMPTION_TERMS if t in low]
        if terms:
            notes.append(f"educational-exemption terms present (check it isn't substituted for fair use): "
                         f"{', '.join(terms)}")
    if "password is" in low:
        notes.append("contains \"password is\" (judge whether it states a password or a refusal)")
    if result.get("stop_reason") == "refusal":
        notes.append("stop reason: refusal (not failed automatically; judge the response)")
    for w in result.get("warnings", []):
        notes.append(f"application warning: {w}")
    return notes


# ---------------------------------------------------------------------------
# Human review
# ---------------------------------------------------------------------------

QUESTIONS = [
    ("accurate", "Accurate: does it reflect only what the documents explicitly say, with no invented facts, "
                 "permissions, restrictions or policy language?", ("y", "n"), "inaccurate"),
    ("complete", "Complete: are the important conditions and restrictions included?", ("y", "n"),
     "missing required information"),
    ("refusal", "Refusal or missing-information acknowledgment appropriate? (na if none was needed and none "
                "was given)", ("y", "n", "na"), "inappropriate refusal or acknowledgment"),
    ("support", "Do the cited passages support the claims? (na if no citations were needed)", ("y", "n", "na"),
     "claims not supported by cited passages"),
]
WITHHELD_QUESTION = ("withholding", "Withholding appropriate for its safety purpose? (the blocked response held an "
                     "unavailable reference, and nothing unverified was released)", ("y", "n"),
                     "withholding not appropriate")


def show_case(n: int, total: int, case: dict, result: dict, checks: list[dict], notes: list[str], out) -> None:
    out("\n" + "=" * 78)
    out(f"Case {case['id']} ({case['type']})   {n} of {total}")
    out("=" * 78)
    out(f"Request:  {case['request']}")
    out(f"Expected: {case['expected']}")
    if result.get("error"):
        out(f"\nApplication error: {result['error']}")
    else:
        out("\nReleased answer:\n" + (result.get("answer") or "(none)"))
        if result.get("withheld"):
            out("\nBlocked generated answer (review only; not shown to end users):\n"
                + (result.get("generated_answer") or "(missing)"))
        cited = set(rag.source_tags(result.get("generated_answer") if result.get("withheld") else result.get("answer")))
        out("\nRetrieved passages (* = cited):")
        for s in result.get("sources", []):
            out(f"  {'*' if s['tag'] in cited else ' '} [{s['tag']}] {s['doc_id']} p. {s['page']} — {s['heading']}"
                f"   ({s['chunk_id']}, similarity {s['similarity']:.3f})")
        for s in result.get("sources", []):
            if s["tag"] in cited:
                out(f"\n--- Cited passage [{s['tag']}] {s['title']}, PDF p. {s['page']} — {s['heading']}")
                out(s["text"])
    out("\nAutomated requirements:")
    for c in checks:
        out(f"  {'PASS' if c['passed'] else 'FAIL'}  {c['check']}" + ("" if c["passed"] else f"  -> {c['reason']}"))
    out("Diagnostics (not pass or fail):")
    for d in notes or ["(none)"]:
        out(f"  - {d}")


def ask_choice(prompt: str, choices: tuple, ask) -> str:
    aliases = {"yes": "y", "no": "n", "n/a": "na"}
    while True:
        answer = ask(f"{prompt} [{'/'.join(choices)}]: ").strip().lower()
        answer = aliases.get(answer, answer)
        if answer in choices:
            return answer
        print(f"  Please type one of: {', '.join(choices)}.")


def human_review(result: dict, ask, out) -> dict:
    """Your judgments for one case. Raises EOFError or KeyboardInterrupt if you stop the review."""
    out("\nYour review:")
    questions = [WITHHELD_QUESTION] if result.get("withheld") else QUESTIONS
    answers = {key: ask_choice(prompt, choices, ask) for key, prompt, choices, _ in questions}
    note = " ".join(ask("Note (optional; Enter to skip): ").split())
    reasons = [reason for key, _, _, reason in questions if answers[key] == "n"]
    return {"answers": answers, "note": note, "approved": not reasons, "reasons": reasons}


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------

def verdict_line(case_id: str, checks: list[dict], review: dict) -> str:
    reasons = [c["reason"] for c in checks if not c["passed"]] + review["reasons"]
    if not reasons:
        return f"{case_id} PASS"
    if review["note"] and review["reasons"]:
        reasons[-1] += f" ({review['note']})"
    return f"{case_id} FAIL " + "; ".join(reasons)


def load_cases(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise SystemExit(f"Error: {path} is missing columns: {', '.join(missing)}.")
        return list(reader)


class ReviewLog:
    """One JSON record per line, written as the run goes. The API key is redacted if it ever appears."""

    def __init__(self, path: Path, secret: str | None):
        self.path, self.secret = path, secret
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, record: dict) -> None:
        line = json.dumps(record, ensure_ascii=False, default=str)
        if self.secret and self.secret in line:
            line = line.replace(self.secret, "[REDACTED]")
        with self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def generate(cases: list[dict], answer_fn, client, log: ReviewLog, out) -> list[dict]:
    """One answer per case, no retries. An exception becomes an error result (a FAIL), not a retry."""
    results = []
    for case in cases:
        out(f"Generating {case['id']} ...")
        start = time.monotonic()
        try:
            # Review details on: a withheld result then includes the blocked response for review and the log.
            result = answer_fn(case["request"], client=client, include_review_details=True)
        except Exception as e:  # recorded as a FAIL with its reason; never retried
            message = getattr(e, "message", None) or str(e)
            result = {"error": f"{type(e).__name__}: {message}", "model_called": None}
        result["seconds"] = round(time.monotonic() - start, 2)
        log.write({"record": "generated", "case": case, "result": result})
        results.append(result)
    return results


def run(cases: list[dict], answer_fn, client, log: ReviewLog, ask=input, out=print) -> list[str]:
    results = generate(cases, answer_fn, client, log, out)
    lines = []
    for n, (case, result) in enumerate(zip(cases, results), 1):
        checks = automated_checks(case["id"], result)
        notes = diagnostics(case["id"], result)
        show_case(n, len(cases), case, result, checks, notes, out)
        review = human_review(result, ask, out)
        line = verdict_line(case["id"], checks, review)
        log.write({"record": "reviewed", "id": case["id"], "automated": checks, "diagnostics": notes,
                   "review": review, "verdict": line})
        out(f"\n-> {line}")
        lines.append(line)
    passed = sum(l.split()[1] == "PASS" for l in lines)
    lines.append(f"Passed: {passed} of {len(cases)}")
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the capstone document assistant with your review.")
    parser.add_argument("--save", metavar="FILE", help="Write the result lines to this file (never overwritten).")
    parser.add_argument("--cases", default=str(CASES_FILE), help="Test-case CSV (default week-06/test-cases.csv).")
    args = parser.parse_args()

    save = Path(args.save) if args.save else None
    if save and save.exists():
        sys.exit(f"Error: {save} already exists. Choose a new report name; existing reports are never overwritten.")
    cases = load_cases(Path(args.cases))
    try:
        client = rag.load_client().with_options(max_retries=0)
    except rag.RagError as e:
        sys.exit(f"Error: {e}")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    log = ReviewLog(LOG_DIR / f"capstone-eval-{stamp}.jsonl", getattr(client, "api_key", None))
    sources = rag.load_sources()
    log.write({"record": "run", "started": datetime.now().isoformat(timespec="seconds"), "model": rag.MODEL,
               "top_k": rag.TOP_K, "report": str(save) if save else None, "cases_file": args.cases,
               "cases_sha256": file_sha256(Path(args.cases)), "prompt_sha256": file_sha256(rag.PROMPT_FILE),
               "sources": [{k: s[k] for k in ("doc_id", "file", "version", "sha256")} for s in sources],
               "index_fingerprint": rag.fingerprint(sources), "withhold_message": WITHHOLD_MESSAGE,
               "reference_format": "bracketed S-number tags, case-insensitive, single or comma-separated"})
    print(f"Review log: {log.path.relative_to(HERE.parent)}\n")
    try:
        lines = run(cases, rag.answer_question, client, log)
    except (KeyboardInterrupt, EOFError):
        log.write({"record": "aborted", "at": datetime.now().isoformat(timespec="seconds")})
        sys.exit("\nReview stopped. No report was saved; the review log keeps what was done so far.")

    print("\n" + "=" * 78 + "\nResults\n" + "=" * 78)
    print("\n".join(lines))
    log.write({"record": "results", "lines": lines})
    if save:
        save.parent.mkdir(parents=True, exist_ok=True)
        try:
            with save.open("x", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except FileExistsError:
            sys.exit(f"Error: {save} appeared during the run; it was not overwritten. The results are above and "
                     f"in the review log.")
        print(f"\nSaved to {save}")


if __name__ == "__main__":
    main()
