# School Document Assistant (capstone prototype)

A command-line tool that helps school employees ask questions about school documents. It uses
retrieval-augmented generation (RAG): it finds the passages most relevant to a question and asks Claude to
answer from those passages only, citing the document and location (section or PDF page) of each one. If the
retrieved passages don't establish an answer, Claude is told to say so.

The public prototype uses a fictional collection: three documents for **Maple Grove Academy**, a fictional
school. Every document, every answer and every passage sent to Claude is labeled:

> Fictional demonstration material. Maple Grove Academy is used here as a fictional school for a course
> prototype. These documents do not represent any real school's policies.

The long-term goal is an authorized deployment with a real school's documents. That collection is
substituted with its own manifest (below); no code changes are needed.

## Files

| File | What it is |
|---|---|
| `rag.py` | The core: collections, PDF and Markdown extraction, chunking, the index, retrieval, and `answer_question()`. No terminal interaction. |
| `ask.py` | The command line. It calls `rag.py` and prints or saves the results. |
| `prompt.txt` | The system prompt sent to Claude. `{organization}` is filled in from the collection's manifest. |
| `demo-documents/` | The fictional Maple Grove Academy collection: `collection.json` and three Markdown documents. Tracked in Git. |
| `sources.json` | Historical: the Week 6 school document list. No longer read by the code; kept unchanged as a record. |
| `school-collection/` | Optional, local: a manifest for an authorized school collection. **Not in Git.** |
| `source-pdfs/` | Optional, local: school PDFs. **Not in Git.** |
| `index/` | Generated: one folder per collection, `index/<collection_id>/`, with the Chroma index and `chunks.jsonl` (the extracted text). **Not in Git.** |
| `logs/` | Answer logs you save with `--save`. **Not in Git.** |

## The demonstration collection

| Document ID | File | Title |
|---|---|---|
| `mga-ai-policy` | `ai-use-policy.md` | Maple Grove Academy AI Use Policy |
| `mga-ai-levels` | `ai-assignment-levels.md` | Maple Grove Academy AI Assignment Levels |
| `mga-copyright` | `copyright-review-guide.md` | Maple Grove Academy Copyright Review Guide |

All three are original fictional material, version "Fictional demonstration edition, 2026-2027". They
contain no real people, contact details, credentials or internal information.

## Choosing a collection

A collection is a folder holding a manifest, `collection.json`, or the manifest file itself. The program uses:

1. `--collection PATH`, if given
2. otherwise the `CAPSTONE_COLLECTION` environment variable, if set
3. otherwise `capstone/demo-documents/`, the fictional collection

There is no fallback. A missing folder or manifest, invalid JSON, a missing field, a duplicate document ID or
a missing document file stops the program with an error. It never switches to another collection.

The manifest:

```json
{
  "collection_id": "maple-grove-demo",
  "organization": "Maple Grove Academy",
  "designation": "Fictional demonstration material",
  "notice": "Fictional demonstration material. ...",
  "documents_dir": ".",
  "documents": [
    {"doc_id": "mga-ai-policy", "file": "ai-use-policy.md", "title": "...", "version": "..."}
  ]
}
```

| Field | Required | What it does |
|---|---|---|
| `collection_id` | yes | Names the collection's index folder, `index/<collection_id>/`. Lowercase letters, digits and hyphens. |
| `organization` | yes | Fills `{organization}` in the system prompt. |
| `documents` | yes | Each document's `doc_id`, `file`, `title` and `version`. A PDF entry may add `heading_parents` (see below). |
| `documents_dir` | no | Where the files are, relative to the manifest. Default: the manifest's folder. |
| `designation` | no | Added to every passage sent to Claude, and to each retrieved source in the results. |
| `notice` | no | Printed at the top of the command line's output, and included in every result. |

### Substituting an authorized school collection

With authorization, put the school's documents in a folder outside Git tracking, write a `collection.json`
for them (with no `designation` or `notice`), and select it:

```
.venv/bin/python capstone/ask.py --collection capstone/school-collection "..."
CAPSTONE_COLLECTION=capstone/school-collection .venv/bin/python capstone/ask.py "..."
```

The `.gitignore` keeps `capstone/school-collection/`, `capstone/source-pdfs/` and every PDF under
`capstone/` out of Git.

The Week 6 evaluator (`week-06/evaluate_capstone.py`) was written for the school documents: its rules name
their document IDs and PDF pages. Run with the default, it would use the fictional collection, and those
rules would not apply. To rerun it against the school collection, select that collection with
`CAPSTONE_COLLECTION`. Its recorded reports in `week-06/runs/` are unaffected.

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

The demonstration collection needs no other setup.

## Source document requirements

Markdown (`.md`):

- `#` is the document's title. `##` and lower headings are sections, nested by level.
- Number each section heading (`## 3. Protected Information`): citations name the section, as "Section 3".
  Markdown has no pages, so a Markdown passage's `page` is empty.
- Text before the first section (the notice) is its own passage, "Document notice".
- Paragraphs are separated by blank lines. Each list item is its own paragraph. Bold, italic and code marks
  are removed. Avoid tables.

PDF (`.pdf`):

- The PDFs must contain text, not scanned images: there is no OCR.
- A heading is found by its font: a short line that is mostly bold, or clearly larger than the body text.
  If the PDF styles a heading like a lower-level one, `heading_parents` in its manifest entry names the
  heading it belongs under.
- A table is read row by row. Each row becomes one line of "column: value" pairs, so the columns aren't mixed together.
- Page numbers are PDF page numbers: the first page of the file is page 1. They aren't the numbers printed on the page.
- Blank pages and cover pages that hold only a title are skipped. A cover page's title (such as "Teacher One-Pager") is kept at the front of the following headings.

Both:

- To add or replace a document, put the file in the collection's folder and list it in `collection.json`.
- The index rebuilds itself the next time you ask a question whenever the manifest (its location or
  contents), any document's contents, or the extraction code version change. Each chunk records its file's
  SHA-256 checksum.

## Running it

From the top of the repository:

```
.venv/bin/python capstone/ask.py "Can I upload student names into an AI tool?"
.venv/bin/python capstone/ask.py                          # ask several questions in a row
.venv/bin/python capstone/ask.py "What does Level 2 mean?" --save capstone/logs/level-2.txt
.venv/bin/python capstone/ask.py "..." --json             # the structured result, as JSON
.venv/bin/python capstone/ask.py --show-chunks            # every extracted chunk
.venv/bin/python capstone/ask.py --show-chunks mga-ai-levels:3   # one document, or one section (or PDF page)
.venv/bin/python capstone/ask.py --rebuild                # rebuild the collection's index now
.venv/bin/python capstone/ask.py --collection PATH "..."  # use another collection
```

Each answer starts with the collection's name and, for the fictional collection, its notice. Then it shows
the retrieved passages, Claude's answer and its citations:

- **Retrieved passages:** each one's source tag, document, location (section or PDF page), heading, chunk ID and similarity.
- **Citations:** each cited tag mapped back to its document, version, location and heading.

`--json` output includes the notice in its `collection` field.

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

One parser, `rag.source_tags()`, reads source references for the application, the evaluator (`week-06/evaluate_capstone.py`) and the citation guardrail. It recognizes square brackets holding one or more S-number tags separated by commas, in any capitalization, with spaces allowed. For example `[S1]`, `[s3]`, `[S1, S999]`, and `[S1][S3]`, which counts as two groups. Each tag is normalized to `S` plus its number, so `[s01]` is `S1`.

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

rag.use_collection("capstone/demo-documents")   # optional: the default unless CAPSTONE_COLLECTION is set
result = answer_question("What questions should I ask to determine if my use is fair use?")
```

`result` is a dict with these keys:

| Key | What it holds |
|---|---|
| `answer` | Claude's answer. |
| `model_called` | Whether Claude was called. |
| `model` | The model that answered. |
| `collection` | The collection used: ID, organization, designation and notice. |
| `withheld` | Whether the citation guardrail withheld the generated answer. |
| `sources` | The retrieved passages: tag, chunk ID, document ID, title, version, file, checksum, page (PDF only), location, designation, heading, similarity, text. |
| `cited_tags` | The tags the answer cites. |
| `citations` | The cited tags that name a retrieved passage, with their document and location. |
| `unknown_tags` | Cited tags that name no retrieved passage. |
| `warnings` | Notes such as unknown tags, an answer with no citations, or a cut-off answer. |
| `stop_reason`, `usage` | The API's stop reason and token counts. |

Nothing is printed and no session starts.

## How retrieval works

Each Markdown section, or each section of each PDF page, becomes one chunk. Its indexed text starts with the document title and the section's headings. The chunks are embedded with Chroma's built-in model and stored in a local Chroma database under `index/<collection_id>/`: files on disk, no server. Each collection has its own index, so one collection's passages never appear in another's results. A question retrieves the 6 most similar chunks, which go to Claude as passages tagged `[S1]` to `[S6]`, each with its document, version, location, section and (for the fictional collection) its designation.
