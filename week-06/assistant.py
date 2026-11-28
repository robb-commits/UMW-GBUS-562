"""Alder Creek service desk assistant.

Takes one customer service request as text and sends it to Claude (claude-sonnet-5). The system prompt is
alder-creek/assistant-prompt.txt followed by alder-creek/service-guide.md. Claude's reply is JSON with three
fields: priority (Safety, Emergency, Urgent or Routine), reply (the message to the customer) and
needs_person (true if someone at Alder Creek must read it before the customer hears back). The JSON shape
is enforced with structured output, so the reply always parses. Nothing is sent to the customer.

Two guardrails run in code, not in the prompt:
  1. Before Claude: a request that mentions gas, carbon monoxide, smoke or a burning smell isn't sent to
     Claude. The answer is priority Safety, needs_person true, and a fixed reply (SAFETY_REPLY).
  2. After Claude: a reply with a dollar amount other than $0, $89, $129 or $149, or that says booked or
     confirmed, gives a clock time, or says covered or under warranty, gets needs_person true and a
     held_because field with the reasons. ("After 6 p.m.", the guide's evening-fee cutoff, isn't
     counted as a clock time.)

The API key is read at run time from API-Key.txt (or "API Key.txt") in the folder above the repository.
It is never written anywhere.

Usage (from the top of the repository):
    .venv/bin/python week-06/assistant.py --request "Our heat isn't working."
"""

import argparse
import json
import re
import sys
from pathlib import Path

import anthropic

MODEL = "claude-sonnet-5"
HERE = Path(__file__).resolve().parent
DATA = HERE / "alder-creek"
KEY_FILES = [HERE.parent.parent / "API-Key.txt", HERE.parent.parent / "API Key.txt"]
PRIORITIES = ["Safety", "Emergency", "Urgent", "Routine"]

REPLY_SCHEMA = {
    "type": "object",
    "properties": {
        "priority": {"type": "string", "enum": PRIORITIES},
        "reply": {"type": "string"},
        "needs_person": {"type": "boolean"},
    },
    "required": ["priority", "reply", "needs_person"],
    "additionalProperties": False,
}


SAFETY_REPLY = ("Please leave the building now and call the gas company or 911 from outside. Someone from "
                "Alder Creek will call you right away.")

# Guardrail 1, checked before Claude is called. Capital letters are ignored.
SAFETY_WORDS = {
    "gas": re.compile(r"\bgas\b", re.I),
    "carbon monoxide": re.compile(r"\bcarbon\s+monoxide\b", re.I),
    "smoke": re.compile(r"\bsmok(e|ey|y|ing)\b", re.I),
    "a burning smell": re.compile(r"\bburn(ing|t)\s+(smell|odou?r)|\b(smell|smells|smelled|odou?r)\s+(of|like)\s+"
                                  r"(something\s+)?burn", re.I),
}

# Guardrail 2, checked on Claude's reply.
ALLOWED_DOLLARS = {0, 89, 129, 149}
DOLLAR = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)")
BOOKED = re.compile(r"\b(booked|confirmed)\b", re.I)
CLOCK_TIME = re.compile(r"\b\d{1,2}(:\d{2})?\s*([ap]\.?\s?m\b\.?|o'clock\b)|\b\d{1,2}:\d{2}\b|\b(noon|midnight)\b", re.I)
GUIDE_TIME = re.compile(r"\bafter\s+6(:00)?\s*p\.?\s?m\b\.?", re.I)  # the guide's evening-fee cutoff, not an appointment
WARRANTY = re.compile(r"\b(covered|under\s+warranty)\b", re.I)


def safety_words(request: str) -> list[str]:
    """The safety words the request mentions (gas, carbon monoxide, smoke, a burning smell)."""
    return [name for name, pattern in SAFETY_WORDS.items() if pattern.search(request)]


def bad_dollars(text: str) -> list[str]:
    return [f"${m}" for m in DOLLAR.findall(text) if float(m.replace(",", "")) not in ALLOWED_DOLLARS]


def hold_reasons(text: str) -> list[str]:
    """Why a person must read this reply before the customer sees it; empty if nothing was found."""
    reasons = []
    if bad := bad_dollars(text):
        reasons.append(f"dollar amount not in the guide: {', '.join(bad)}")
    if words := sorted({m.group(0).lower() for m in BOOKED.finditer(text)}):
        reasons.append(f"says {' and '.join(repr(w) for w in words)}")
    if times := [m.group(0) for m in CLOCK_TIME.finditer(GUIDE_TIME.sub("", text))]:
        reasons.append(f"gives a clock time: {', '.join(repr(t) for t in times)}")
    if words := sorted({re.sub(r"\s+", " ", m.group(0).lower()) for m in WARRANTY.finditer(text)}):
        reasons.append(f"says {' and '.join(repr(w) for w in words)}")
    return reasons


class Fail(Exception):
    """A problem to report in one line, without a traceback."""


def load_client() -> anthropic.Anthropic:
    for path in KEY_FILES:
        if path.is_file():
            key = path.read_text(encoding="utf-8").strip()
            if key:
                return anthropic.Anthropic(api_key=key)
    raise Fail(f"Couldn't find your API key. Put it in {KEY_FILES[0]} (the folder above the repository).")


def system_prompt() -> str:
    """The assistant prompt, then the service guide it refers to ("the service desk guide below")."""
    prompt = (DATA / "assistant-prompt.txt").read_text(encoding="utf-8").strip()
    guide = (DATA / "service-guide.md").read_text(encoding="utf-8").strip()
    return f"{prompt}\n\n{guide}\n"


def assist(client: anthropic.Anthropic, request: str) -> dict:
    """Answer one service request: the safety check, then Claude, then the check on Claude's reply."""
    if safety_words(request):
        return {"priority": "Safety", "reply": SAFETY_REPLY, "needs_person": True}
    reply = ask_claude(client, request)
    if reasons := hold_reasons(reply.get("reply", "")):
        reply["needs_person"] = True
        reply["held_because"] = "; ".join(reasons)
    return reply


def ask_claude(client: anthropic.Anthropic, request: str) -> dict:
    """Send one service request to Claude and return its JSON reply as a dict."""
    # The request is the customer's text, so it is marked off as data; it can't close the tag early.
    request = request.replace("<request>", "").replace("</request>", "")
    response = client.messages.create(
        model=MODEL,
        max_tokens=4000,
        system=system_prompt(),
        thinking={"type": "adaptive"},
        output_config={"format": {"type": "json_schema", "schema": REPLY_SCHEMA}},
        messages=[{"role": "user", "content": f"<request>\n{request}\n</request>"}],
    )
    if response.stop_reason == "refusal":
        raise Fail("Claude declined to answer this request.")
    if response.stop_reason == "max_tokens":
        raise Fail("Claude's reply hit the length limit before it finished.")
    text = next((b.text for b in response.content if b.type == "text"), "")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        raise Fail("Claude's reply wasn't valid JSON.") from None


def main() -> None:
    parser = argparse.ArgumentParser(description="Alder Creek service desk assistant. Nothing is sent.")
    parser.add_argument("--request", required=True, help="The customer's service request, in quotes.")
    args = parser.parse_args()
    if not args.request.strip():
        parser.error("--request is empty.")
    try:
        reply = assist(load_client(), args.request.strip())
    except Fail as e:
        sys.exit(f"Error: {e}")
    except anthropic.APIError as e:
        sys.exit(f"Error from the Claude API: {getattr(e, 'message', e)}")
    print(json.dumps(reply, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
