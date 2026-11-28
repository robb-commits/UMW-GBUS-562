# FCS Document Assistant (capstone prototype)

A command-line tool that helps school employees ask questions about three Fredericksburg Christian School
(FCS) documents. It uses retrieval-augmented generation (RAG): it finds the passages most relevant to a
question and asks Claude to answer from those passages only, citing the document and PDF page of each one.
If the retrieved passages don't establish an answer, Claude is told to say so.

This is the baseline build. It has no evaluation program and no code guardrail yet.

## Files

| File | What it is |
|---|---|
| `rag.py` | The core: PDF extraction, chunking, the index, retrieval, and `answer_question()`. No terminal interaction. |
| `ask.py` | The command line. It calls `rag.py` and prints or saves the results. |
| `prompt.txt` | The system prompt sent to Claude. |
| `sources.json` | The source documents: document ID, file name, title and version. |
| `source-pdfs/` | The source PDFs. **Not in Git** (see below). |
| `index/` | Generated: the Chroma index and `chunks.jsonl` (the extracted text). **Not in Git.** |
| `logs/` | Answer logs you save with `--save`. **Not in Git.** |

## Setup

1. Use the repository's virtual environment. It already has everything needed: `anthropic`, `chromadb`
   and `pdfplumber`. From the top of the repository:

   ```
   .venv/bin/python -m pip install anthropic chromadb pdfplumber   # only if they're missing
   ```

   Chroma downloads its embedding model (`all-MiniLM-L6-v2`) the first time it builds an index, if it
   isn't already cached.

2. Put your Anthropic API key in `API-Key.txt` in the folder that contains the repository, outside the
   repository. The program reads it from there at run time, from nowhere else, and never prints or saves it.

3. Put the three source PDFs in `capstone/source-pdfs/`, with exactly these file names:

   | Document ID | File name | Title | Version |
   |---|---|---|---|
   | `ai-levels` | `AI Usage Assignment Levels.pdf` | AI Assignment Levels | Undated one-page sheet |
   | `ai-policy` | `FCS AI Policy 2025-2026.pdf` | FCS AI Usage Policy | Academic Year 2025-2026; effective February 2026 |
   | `copyright` | `FCS copyright policy.pdf` | FCS Copyright Policy | June 2022 |

## Source document requirements

- The PDFs must contain text, not scanned images: there is no OCR.
- A heading is found by its font: a short line that is mostly bold, or clearly larger than the body text.
- A table is read row by row. Each row becomes one line of "column: value" pairs, so the columns aren't mixed together.
- Page numbers are PDF page numbers: the first page of the file is page 1. They aren't the numbers printed on the page.
- Blank pages and cover pages that hold only a title are skipped. A cover page's title (such as "Teacher One-Pager") is kept at the front of the following headings.
- To add or replace a document, put its PDF in `source-pdfs/` and add an entry to `sources.json`. The index rebuilds itself the next time you ask a question.
- The index also rebuilds itself when a PDF's contents, `sources.json` or the extraction code version change. Each chunk records its PDF's SHA-256 checksum.

## Running it

From the top of the repository:

```
.venv/bin/python capstone/ask.py "Can I upload student names into an LLM?"
.venv/bin/python capstone/ask.py                          # ask several questions in a row
.venv/bin/python capstone/ask.py "What does level 2 usage mean?" --save capstone/logs/level-2.txt
.venv/bin/python capstone/ask.py "..." --json             # the structured result, as JSON
.venv/bin/python capstone/ask.py --show-chunks            # every extracted chunk
.venv/bin/python capstone/ask.py --show-chunks ai-policy:9    # one document, or one page
.venv/bin/python capstone/ask.py --rebuild                # rebuild the index now
```

Each answer shows the retrieved passages, Claude's answer and its citations:

- **Retrieved passages:** each one's source tag, document, PDF page, heading, chunk ID and similarity.
- **Citations:** each cited tag mapped back to its document, version, page and heading.

A citation shows where a statement claims to come from. It doesn't prove that the passage supports the statement: check that against the passage.

### Citation guardrail

After Claude generates an answer and before it is released, every source tag in the supported format (below) is checked against the tags of the retrieved passages. If any tag names no retrieved passage, the whole answer is withheld and this fixed message is released instead:

> This answer included an unavailable source reference and could not be displayed. Please consult the source documents or contact your administrator.

- The output then shows `Withheld by the citation guardrail: yes`, and lists no citations.
- **The rule is strict:** a refusal that only repeats an unavailable tag ("I can't cite [S999]") is withheld too. This is a known false alarm.
- **What it doesn't do:**
  - it doesn't establish factual accuracy
  - it doesn't detect other citation formats
  - it doesn't require citations, so a missing-information reply with no tags is released
- **Ordinary output never includes the blocked answer:** that covers `ask.py`'s terminal output, `--json` and `--save`.
- **The blocked answer for review:** only a caller that passes `answer_question(..., include_review_details=True)` gets it, along with `unavailable_tags` and `withheld_reason`. The evaluator does this. The guardrail runs either way.

### Supported source-reference format

One parser, `rag.source_tags()`, reads source references for the application, the evaluator (`week-06/evaluate_capstone.py`) and the later citation guardrail. It recognizes square brackets holding one or more S-number tags separated by commas, in any capitalization, with spaces allowed. For example `[S1]`, `[s3]`, `[S1, S999]`, and `[S1][S3]`, which counts as two groups. Each tag is normalized to `S` plus its number, so `[s01]` is `S1`.

**Limitation:** other ways of naming a source are not detected. Examples:

- `(S999)`
- a bare `S999`
- `[Source 999]`
- ranges such as `[S1–S3]`
- `[S1; S2]` or `[S1 and S2]`
- full-width brackets
- footnotes or URLs

## Using it from other code

```python
import sys; sys.path.insert(0, "capstone")
from rag import answer_question

result = answer_question("What questions should I ask to determine if my use is fair use?")
```

`result` is a dict with these keys:

| Key | What it holds |
|---|---|
| `answer` | Claude's answer. |
| `model_called` | Whether Claude was called. |
| `model` | The model that answered. |
| `sources` | The retrieved passages: tag, chunk ID, document ID, title, version, file, checksum, PDF page, heading, similarity, text. |
| `cited_tags` | The tags the answer cites. |
| `citations` | The cited tags that name a retrieved passage, with their document and page. |
| `unknown_tags` | Cited tags that name no retrieved passage. |
| `warnings` | Notes such as unknown tags, an answer with no citations, or a cut-off answer. |
| `stop_reason`, `usage` | The API's stop reason and token counts. |

Nothing is printed and no session starts.

## How retrieval works

Each section of each page becomes one chunk. Its indexed text starts with the document title and the section's headings. The chunks are embedded with Chroma's built-in model and stored in a local Chroma database under `index/`: files on disk, no server. A question retrieves the 6 most similar chunks, which go to Claude as passages tagged `[S1]` to `[S6]`.
