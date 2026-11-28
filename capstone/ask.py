"""Command line for the FCS document assistant. The work is done in rag.py; this file only reads
arguments, prints results and saves them.

Usage (from the top of the repository):
    .venv/bin/python capstone/ask.py "Can I upload student names into an LLM?"
    .venv/bin/python capstone/ask.py                       # ask several questions in a row
    .venv/bin/python capstone/ask.py --show-chunks         # print every extracted chunk
    .venv/bin/python capstone/ask.py --show-chunks copyright:2   # only one document, or one page
    .venv/bin/python capstone/ask.py --rebuild             # rebuild the index from the PDFs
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
    out = [f"Question: {r['question']}", "", f"Retrieved passages (top {len(r['sources'])}, Chroma embeddings):"]
    for s in r["sources"]:
        out.append(f"  [{s['tag']}] {s['title']}, PDF p. {s['page']} — {s['heading']}"
                   f"   (chunk {s['chunk_id']}, similarity {s['similarity']:.3f})")
    out += ["", f"Answer ({r['model']}):" if r["model_called"] else "Answer (Claude was not called):", "", r["answer"], ""]
    out.append(f"Withheld by the citation guardrail: {'yes' if r.get('withheld') else 'no'}")
    out.append("Citations:")
    if r["citations"]:
        for c in r["citations"]:
            out.append(f"  [{c['tag']}] {c['title']} ({c['version']}), PDF p. {c['page']} — {c['heading']}"
                       f"   (chunk {c['chunk_id']})")
    else:
        out.append("  (none)")
    for w in r["warnings"]:
        out.append(f"Warning: {w}")
    if r["usage"]:
        out.append(f"\nTokens: {r['usage']['input_tokens']} in, {r['usage']['output_tokens']} out.")
    return "\n".join(out)


def show_chunks(selector: str) -> str:
    doc, _, page = selector.partition(":")
    out = []
    chunks = rag.make_chunks()
    for c in chunks:
        if doc and doc != "all" and c["doc_id"] != doc:
            continue
        if page and str(c["page"]) != page:
            continue
        out.append(f"== {c['chunk_id']} | {c['title']} ({c['version']}) | PDF p. {c['page']} | {c['section_path']}")
        out.append(c["text"] + "\n")
    out.append(f"{sum(1 for l in out if l.startswith('== '))} of {len(chunks)} chunks shown.")
    return "\n".join(out)


def save(path: str | None, text: str) -> None:
    if path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n", encoding="utf-8")
        print(f"\nSaved to {p}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Answer questions about FCS documents with cited passages.")
    parser.add_argument("question", nargs="?", help="The question. Leave it out to ask several in a row.")
    parser.add_argument("--rebuild", action="store_true", help="Rebuild the index from the source PDFs.")
    parser.add_argument("--show-chunks", nargs="?", const="all", metavar="DOC[:PAGE]",
                        help="Print the extracted chunks: all, a document ID (ai-policy), or a page (ai-policy:9).")
    parser.add_argument("--json", action="store_true", help="Print the structured result as JSON.")
    parser.add_argument("--save", metavar="FILE", help="Also write the output to this file (e.g. capstone/logs/q1.txt).")
    parser.add_argument("--top-k", type=int, default=rag.TOP_K, help=f"Passages to retrieve (default {rag.TOP_K}).")
    args = parser.parse_args()

    try:
        if args.rebuild:
            report = rag.build_index()
            print(f"Built the index: {report['chunks']} chunks "
                  f"({', '.join(f'{d}: {n}' for d, n in report['documents'].items())}).")
        if args.show_chunks:
            text = show_chunks(args.show_chunks)
            print(text)
            save(args.save, text)
            return
        if args.rebuild and not args.question:
            return
        client = rag.load_client()
        outputs = []

        def run(question: str) -> None:
            result = rag.public_result(rag.answer_question(question, client=client, top_k=args.top_k))
            text = json.dumps(result, indent=2, ensure_ascii=False) if args.json else format_result(result)
            print(text)
            outputs.append(text)

        if args.question:
            run(args.question)
        else:
            while (question := ask_input()) is not None:
                run(question)
                print()
        if outputs:
            save(args.save, ("\n\n" + "=" * 70 + "\n\n").join(outputs))
    except rag.RagError as e:
        sys.exit(f"Error: {e}")
    except anthropic.APIError as e:
        sys.exit(f"Error from the Claude API: {getattr(e, 'message', e)}")


def ask_input() -> str | None:
    try:
        q = input("Question (blank line to quit): ")
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    return q if q.strip() else None


if __name__ == "__main__":
    main()
