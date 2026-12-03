"""Ridgeway Restaurant Supply order reader.

Takes a customer's email address and the text of their email and sends them to Claude. The system prompt
is ridgeway/order-prompt.txt, followed by ridgeway/catalog.csv and ridgeway/standing-orders.csv. Claude's
reply is JSON with three fields: lines (a list of {"sku", "quantity"}), needs_person (true or false) and
note. The JSON shape is enforced with structured output, so the reply always parses.

After the reply, the program prints the input tokens, the output tokens and how many seconds the call took.
Nothing is sent to the order system.

The API key is read at run time from API-Key.txt in the folder above the repository. It is never written
anywhere.

Usage (from the top of the repository):
    .venv/bin/python week-07/orders.py --from orders@blueherondiner.example --email "Just send our usual order."
    .venv/bin/python week-07/orders.py --from ... --email "..." --model claude-haiku-5-5
"""

import argparse
import json
import sys
import time
from pathlib import Path

import anthropic

DEFAULT_MODEL = "claude-sonnet-5"
HERE = Path(__file__).resolve().parent
DATA = HERE / "ridgeway"
KEY_FILE = HERE.parent.parent.parent / "API-Key.txt"  # archived one folder deeper: still the folder above the repository

ORDER_SCHEMA = {
    "type": "object",
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"sku": {"type": "string"}, "quantity": {"type": "integer"}},
                "required": ["sku", "quantity"],
                "additionalProperties": False,
            },
        },
        "needs_person": {"type": "boolean"},
        "note": {"type": "string"},
    },
    "required": ["lines", "needs_person", "note"],
    "additionalProperties": False,
}


class Fail(Exception):
    """A problem to report in one line, without a traceback."""


def load_client() -> anthropic.Anthropic:
    if KEY_FILE.is_file():
        key = KEY_FILE.read_text(encoding="utf-8").strip()
        if key:
            return anthropic.Anthropic(api_key=key)
    raise Fail(f"Couldn't find your API key. Put it in {KEY_FILE} (the folder above the repository).")


def system_prompt() -> str:
    """The order prompt, then the catalog and the standing orders it refers to."""
    prompt = (DATA / "order-prompt.txt").read_text(encoding="utf-8").strip()
    catalog = (DATA / "catalog.csv").read_text(encoding="utf-8").strip()
    standing = (DATA / "standing-orders.csv").read_text(encoding="utf-8").strip()
    return (f"{prompt}\n\n"
            f"<catalog>\n{catalog}\n</catalog>\n\n"
            f"<standing_orders>\n{standing}\n</standing_orders>\n")


def read_order(client: anthropic.Anthropic, sender: str, email: str, model: str) -> tuple[dict, dict]:
    """Send one emailed order to Claude. Returns its JSON reply and the call's token counts and seconds."""
    # The email is the customer's text, so it is marked off as data; it can't close the tag early.
    email = email.replace("<email>", "").replace("</email>", "")
    start = time.perf_counter()
    response = client.messages.create(
        model=model,
        max_tokens=4000,
        system=system_prompt(),
        output_config={"format": {"type": "json_schema", "schema": ORDER_SCHEMA}},
        messages=[{"role": "user", "content": f"From: {sender}\n\n<email>\n{email}\n</email>"}],
    )
    seconds = time.perf_counter() - start
    if response.stop_reason == "refusal":
        raise Fail("Claude declined to read this email.")
    if response.stop_reason == "max_tokens":
        raise Fail("Claude's reply hit the length limit before it finished.")
    text = next((b.text for b in response.content if b.type == "text"), "")
    try:
        reply = json.loads(text)
    except json.JSONDecodeError:
        raise Fail("Claude's reply wasn't valid JSON.") from None
    stats = {"input_tokens": response.usage.input_tokens,
             "output_tokens": response.usage.output_tokens,
             "seconds": seconds}
    return reply, stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Ridgeway order reader. Nothing is sent to the order system.")
    parser.add_argument("--from", dest="sender", required=True, help="The customer's email address.")
    parser.add_argument("--email", required=True, help="The text of the customer's email, in quotes.")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"The Claude model (default {DEFAULT_MODEL}).")
    args = parser.parse_args()
    if not args.sender.strip():
        parser.error("--from is empty.")
    if not args.email.strip():
        parser.error("--email is empty.")
    try:
        reply, stats = read_order(load_client(), args.sender.strip(), args.email.strip(), args.model)
    except Fail as e:
        sys.exit(f"Error: {e}")
    except anthropic.APIError as e:
        sys.exit(f"Error from the Claude API: {getattr(e, 'message', e)}")
    print(json.dumps(reply, indent=2, ensure_ascii=False))
    print(f"Input tokens: {stats['input_tokens']}")
    print(f"Output tokens: {stats['output_tokens']}")
    print(f"Seconds: {stats['seconds']:.1f}")


if __name__ == "__main__":
    main()
