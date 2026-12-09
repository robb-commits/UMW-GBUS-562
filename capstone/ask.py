"""Command line for the school document assistant. The work is done in rag.py; this file only reads
arguments, prints results and saves them.

It uses the fictional Maple Grove Academy collection (capstone/demo-documents/) unless --collection or the
CAPSTONE_COLLECTION environment variable names another. A missing or invalid collection is an error.

Usage (from the top of the repository):
    .venv/bin/python capstone/ask.py "Can I upload student names into an AI tool?"
    .venv/bin/python capstone/ask.py                       # ask several questions in a row
    .venv/bin/python capstone/ask.py --show-chunks         # print every extracted chunk
    .venv/bin/python capstone/ask.py --show-chunks mga-ai-levels:3   # one document, or one section or PDF page
    .venv/bin/python capstone/ask.py --rebuild             # rebuild the collection's index
    .venv/bin/python capstone/ask.py --collection PATH "..."   # use another collection
    .venv/bin/python capstone/ask.py "..." --json          # print the structured result as JSON
    .venv/bin/python capstone/ask.py "..." --save capstone/logs/q1.txt
"""

import argparse
import json
import sys
from pathlib import Path

import anthropic

import rag


def format_result(r: dict) -> str:
    r = rag.public_result(r)  # never show private review fields, even if a caller passes them
    out = header(r["collection"])
    initial = sum(1 for s in r["sources"] if not s.get("added_from"))
    added = len(r["sources"]) - initial
    out += [f"Question: {r['question']}", "",
            f"Retrieved passages (top {initial}, Chroma embeddings"
            + (f", plus {added} added by section reference):" if added else "):")]
    for s in r["sources"]:
        via = f", added: {s['reference']} referenced in [{s['added_from']}]" if s.get("added_from") else ""
        out.append(f"  [{s['tag']}] {s['title']}, {s['location']} — {s['heading']}"
                   f"   (chunk {s['chunk_id']}, similarity {s['similarity']:.3f}{via})")
    out += ["", f"Answer ({r['model']}):" if r["model_called"] else "Answer (Claude was not called):", "", r["answer"], ""]
    out.append(f"Withheld by the citation guardrail: {'yes' if r.get('withheld') else 'no'}")
    out.append("Citations:")
    if r["citations"]:
        for c in r["citations"]:
            out.append(f"  [{c['tag']}] {c['title']} ({c['version']}), {c['location']} — {c['heading']}"
                       f"   (chunk {c['chunk_id']})")
    else:
        out.append("  (none)")
    for w in r["warnings"]:
        out.append(f"Warning: {w}")
    if r["usage"]:
        thinking = r["usage"].get("thinking_tokens")
        out.append(f"\nTokens: {r['usage']['input_tokens']} in, {r['usage']['output_tokens']} out"
                   + (f" (including {thinking} thinking)." if thinking is not None else "."))
    return "\n".join(out)


def header(collection: dict) -> list[str]:
    """The collection line, and the notice for fictional material, shown before any output."""
    out = [f"Collection: {collection['collection_id']} ({collection['organization']})"]
    if collection.get("notice"):
        out.append(f"Notice: {collection['notice']}")
    return out + [""]


def show_chunks(selector: str, collection: dict) -> str:
    """Chunks of the collection: all, one document ID, or DOC:N for PDF page N or Markdown section N."""
    doc, _, place = selector.partition(":")
    out = header(rag.collection_info(collection))
    chunks = rag.make_chunks(collection=collection)
    for c in chunks:
        if doc and doc != "all" and c["doc_id"] != doc:
            continue
        number = str(c["page"]) if c["page"] is not None else c["location"].removeprefix("Section ")
        if place and place != number:
            continue
        out.append(f"== {c['chunk_id']} | {c['title']} ({c['version']}) | {c['location']} | {c['section_path']}")
        out.append(c["text"] + "\n")
    out.append(f"{sum(1 for l in out if l.startswith('== '))} of {len(chunks)} chunks shown.")
    return "\n".join(out)


def save(path: str | None, text: str, info) -> None:
    if path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n", encoding="utf-8")
        print(f"\nSaved to {p}", file=info)


def recorded_line(r: dict) -> str:
    """Shown only after the run-log record was written."""
    log = r.get("run_log")
    return f"Recorded in {log['path']} (run {log['run_id']})." if log else ""


def main() -> None:
    parser = argparse.ArgumentParser(description="Answer questions about school documents with cited passages.")
    parser.add_argument("question", nargs="?", help="The question. Leave it out to ask several in a row.")
    parser.add_argument("--collection", metavar="PATH",
                        help=f"The collection: a folder holding {rag.MANIFEST_NAME}, or the manifest file. "
                             f"Default: ${rag.COLLECTION_ENV} if set, otherwise capstone/demo-documents/.")
    parser.add_argument("--rebuild", action="store_true", help="Rebuild the collection's index.")
    parser.add_argument("--show-chunks", nargs="?", const="all", metavar="DOC[:N]",
                        help="Print the extracted chunks: all, a document ID (mga-ai-levels), or one Markdown "
                             "section or PDF page (mga-ai-levels:3).")
    parser.add_argument("--json", action="store_true",
                        help="Print the structured result as one JSON object (needs a question). Messages go to "
                             "standard error.")
    parser.add_argument("--save", metavar="FILE", help="Also write the output to this file (e.g. capstone/logs/q1.txt).")
    parser.add_argument("--top-k", type=int, default=rag.TOP_K, help=f"Passages to retrieve (default {rag.TOP_K}).")
    args = parser.parse_args()
    if args.json and (not args.question or args.show_chunks):
        parser.error("--json needs a question, and can't be combined with --show-chunks.")
    info = sys.stderr if args.json else sys.stdout  # with --json, standard output holds only the JSON object

    try:
        # Validate the selection now: an invalid collection is an error, never a switch to another one.
        collection = rag.use_collection(args.collection) if args.collection else rag.load_collection()
        if args.rebuild:
            report = rag.build_index(collection)
            print(f"Built the {report['collection_id']} index: {report['chunks']} chunks "
                  f"({', '.join(f'{d}: {n}' for d, n in report['documents'].items())}).", file=info)
        if args.show_chunks:
            text = show_chunks(args.show_chunks, collection)
            print(text)
            save(args.save, text, info)
            return
        if args.rebuild and not args.question:
            return
        client = rag.load_client()
        outputs = []

        def show(result: dict) -> None:
            result = rag.public_result(result)
            if args.json:
                text = json.dumps(result, indent=2, ensure_ascii=False)
            else:
                text = format_result(result)
                if line := recorded_line(result):
                    text += "\n" + line
            print(text)
            outputs.append(text)

        def run(question: str) -> None:
            try:
                result = rag.answer_question(question, client=client, top_k=args.top_k)
            except rag.RunLogError as e:
                if e.result is not None:  # the answer exists, but its record wasn't written: show both
                    show(e.result)
                    if outputs:
                        save(args.save, outputs[-1], info)
                raise
            show(result)

        if args.question:
            run(args.question)
        else:
            while (question := ask_input()) is not None:
                run(question)
                print()
        if outputs:
            save(args.save, ("\n\n" + "=" * 70 + "\n\n").join(outputs), info)
    except rag.RagError as e:  # including RunLogError: the run was not recorded
        sys.exit(f"Error: {e}")
    except anthropic.APIError as e:
        error = rag.safe_error(e)
        sys.exit(f"Error from the Claude API ({error['type']}): {error['message']} "
                 f"The failed request is recorded in the run log.")
    except KeyboardInterrupt:
        sys.exit("\nInterrupted.")


def ask_input() -> str | None:
    try:
        q = input("Question (blank line to quit): ")
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    return q if q.strip() else None


if __name__ == "__main__":
    main()
