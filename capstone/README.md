# School Document Assistant (capstone prototype)

## What It Does

Faculty and staff often need to interpret school policies on AI use, assignment levels and copyright. Finding
the answer means searching long documents section by section, sometimes while a student or colleague waits.
This prototype is a command-line reference assistant for school faculty and staff. Students are discussed in
the policies, and questions about what the policies require of students are in scope, but students are not
intended users. The prototype doesn't authenticate users or restrict access to faculty and staff: anyone who
can run it can ask questions.

It uses retrieval-augmented generation (RAG): it finds the passages most relevant to a question and asks
Claude to answer from those passages only, citing the document and location (section or PDF page) of each
one. If the retrieved passages don't establish an answer, Claude is told to say so. A citation guardrail
withholds any answer that cites a passage that wasn't retrieved, and every request is recorded in a run log.
Answers are drafts: the person asking checks them against the cited passages before relying on them.

The public prototype uses a fictional collection: three documents for **Maple Grove Academy**, a fictional
school. Every document, every answer and every passage sent to Claude is labeled:

> Fictional demonstration material. Maple Grove Academy is used here as a fictional school for a course
> prototype. These documents do not represent any real school's policies.

The long-term goal is an authorized deployment with a real school's documents. That collection is
substituted with its own manifest (below); no code changes are needed.

See also the [writeup](writeup.md) and the [failure analysis](failure-analysis.md).

## Demo

![How a question is answered: a faculty or staff question, retrieval of six passages from the fictional Maple Grove Academy documents, up to three section-reference passages, a source-cited answer from Claude, the citation guardrail, release of the answer or the fixed withholding message, and review by the faculty or staff member, with every request recorded in the run log](architecture.svg)

[Watch or download the narrated demo (4:59)](demo.mp4)

## How to Run

You need Python 3 (the prototype was built with Python 3.13), Git, and an Anthropic API key.

1. Clone the repository and create a virtual environment in it:

   ```
   git clone https://github.com/robb-commits/UMW-GBUS-562.git
   cd UMW-GBUS-562
   python3 -m venv .venv
   .venv/bin/python -m pip install -r capstone/requirements.txt
   ```

   This installs `anthropic` (the Claude API), `chromadb` (the vector database), `pdfplumber` (PDF
   reading) and `streamlit` (the local web page), at the versions in `capstone/requirements.txt`. On Windows, use `.venv\Scripts\python` in
   place of `.venv/bin/python`.

2. Put your Anthropic API key in a file named `API-Key.txt` in the folder that **contains** the repository
   folder, outside the repository. For example, if you cloned into `~/code/UMW-GBUS-562`, the key goes in
   `~/code/API-Key.txt`. The program reads it from there at run time, from nowhere else, and never prints
   or saves it. Never put the key inside the repository.

3. Ask a question, from the top of the repository. The tracked fictional Maple Grove Academy collection in
   `capstone/demo-documents/` is used by default, so no other setup is needed:

   ```
   .venv/bin/python capstone/ask.py "A student asks whether they may brainstorm with AI when I have not specified an assignment level. What does the policy require?"
   ```

   The first run builds the collection's index in `capstone/index/`, and Chroma downloads its embedding
   model (`all-MiniLM-L6-v2`) if it isn't already cached.

Each question is a real, billed call to the Claude API, and each one is appended to the run log
`capstone/runs/log.jsonl` (see [The run log](#the-run-log)).

Other commands:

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

`--json` prints one JSON object and nothing else on standard output, so it can be parsed; it needs a question.
The notice is inside the object (`collection.notice`), and messages and errors go to standard error.

### Web page (local demonstration)

`web.py` is a browser page for the same application: a faculty or staff member types a question, clicks
**Ask**, and sees the released answer, its citations and the supporting source passages. It calls the same
`answer_question()` as the command line, so retrieval, the prompt, the citation guardrail and the run log are
identical. It always uses the fictional collection in `capstone/demo-documents/` and `claude-sonnet-5`.

After the installation steps above, launch it from the top of the repository:

```
.venv/bin/python -m streamlit run capstone/web.py --server.address 127.0.0.1 --server.headless true --browser.gatherUsageStats false --client.showErrorDetails none --client.toolbarMode minimal
```

Then open <http://127.0.0.1:8501> in a browser on the same computer. Stop the server with Ctrl-C.

- **Local only:** `--server.address 127.0.0.1` makes the server listen on this computer only. As an extra
  safeguard, the page refuses to show the question form if it was started with another address; that check
  doesn't change where the server listens. Don't deploy it or expose it to a network.
- **No login:** the page doesn't authenticate users or restrict access to faculty and staff.
- **Billed and logged:** each click of **Ask** with a non-empty question is one billed Claude API call and one
  run-log record, exactly like the command line. Opening the page, typing and opening source passages make
  no calls. A very fast double click can still send the question twice.
- **Fictional questions only:** don't enter student names or other personal information.
- **What it shows:** a withheld answer appears as the guardrail's fixed message with a short status line.
  "Recorded in capstone/runs/log.jsonl (run …)" appears only after the application confirms the record was
  written. If it can't confirm that, the page says so.

## Files

| File | What it is |
|---|---|
| `rag.py` | The core: collections, PDF and Markdown extraction, chunking, the index, retrieval, and `answer_question()`. No terminal interaction. |
| `ask.py` | The command line. It calls `rag.py` and prints or saves the results. |
| `web.py` | The local Streamlit web page. It calls the same `rag.answer_question()` and shows the public result. |
| `prompt.txt` | The system prompt sent to Claude. `{organization}` is filled in from the collection's manifest. |
| `demo-documents/` | The fictional Maple Grove Academy collection: `collection.json` and three Markdown documents. Tracked in Git. |
| `sources.json` | Historical: the Week 6 school document list. No longer read by the code; kept unchanged as a record. |
| `school-collection/` | Optional, local: a manifest for an authorized school collection. **Not in Git.** |
| `source-pdfs/` | Optional, local: school PDFs. **Not in Git.** |
| `index/` | Generated: one folder per collection, `index/<collection_id>/`, with the Chroma index and `chunks.jsonl` (the extracted text). **Not in Git.** |
| `requirements.txt` | The application's direct dependencies, at the versions in the working `.venv`. |
| `failure-analysis.md` | Failures found in review, their causes, and the changes made in response. |
| `runs/log.jsonl` | **The public run log**: one record per request to the fictional demo collection, written only by the application. Tracked in Git. Created by the first real request. |
| `logs/` | Answer logs you save with `--save`, and private run logs for other collections (`logs/runs/`). **Not in Git.** |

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
`CAPSTONE_COLLECTION`. Its recorded reports in `week-06/runs/` are unaffected. Its requests are logged
like any other (see the run log), in the private log for the school collection.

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

## The run log

Every question the application answers appends one JSON record (one line) to a run log. The record is
written by `answer_question()` in `rag.py`, and nowhere else, so a request through `ask.py` or through other
code (such as the evaluator) is logged once. `--rebuild` and `--show-chunks` answer no question and write
nothing. Records are only appended: earlier records, including failures, are never changed.

### Public and private logs

| Log | Which requests | In Git |
|---|---|---|
| `capstone/runs/log.jsonl` | Requests to the fictional demo collection only | Yes: the capstone's required log |
| `capstone/logs/runs/<collection_id>.jsonl` | Requests to any other collection: an authorized school collection, a copy of the demo elsewhere, a test collection | No |

A request goes to the public log only if the manifest is `capstone/demo-documents/collection.json` **and**
every document it lists resolves inside `capstone/demo-documents/` (symbolic links are followed). If that
manifest lists a document outside the folder, the request is refused before anything runs, and nothing is
logged. An invalid collection or an empty question is refused before logging too.

### Fields

The assignment's seven fields come first:

| Field | Value |
|---|---|
| `timestamp` | When the request started, in UTC (`+00:00`) |
| `model` | The model the API reported in its response. Without a response, the model requested. |
| `input` | The question exactly as submitted. `processed_input` is the text actually used, with surrounding whitespace removed. |
| `output` | The released answer: the guardrail's fixed message if it withheld the answer. `null` after an error. |
| `input_tokens`, `output_tokens` | The API's reported usage (see token accounting below) |
| `seconds` | Time spent in the Claude API call(s) for this request, added together, measured by the application |

Then: `run_id`, `status`, `error` (type, message, and for API errors the HTTP status, error type and
request ID), `processed_input`, `model_requested`, `model_called`, `api_response_received`, `stop_reason`,
`withheld`, `cache_creation_input_tokens`, `cache_read_input_tokens`, `thinking_tokens`, `collection_id`,
`collection_fingerprint` (the index fingerprint), `prompt_sha256` (of the system prompt actually sent),
`top_k`, `sources` (each retrieved passage's tag, chunk ID, document ID and location, plus `added_from` for a
passage added by section reference) and `cited_tags`.

The log never holds a withheld answer's blocked text or the evaluator's review details, and never holds the
API key: error messages are reduced to safe descriptions, with anything that looks like a key removed.

### Status

`status` describes how the request **ran**. It says nothing about whether the answer is correct, complete
or useful: that takes a person's review.

| `status` | Meaning |
|---|---|
| `completed` | Claude's response finished normally (stop reason `end_turn` or `stop_sequence`) with text, and an answer, or the guardrail's fixed message, was released. An answer in which Claude declines is `completed`. |
| `truncated` | The response was cut off at the length limit (`max_tokens`). |
| `api_refusal` | The API itself stopped the response (stop reason `refusal`); any text may be partial. |
| `empty_response` | The response contained no text. |
| `incomplete` | Any other stop reason. |
| `no_model_call` | No passages were retrieved, so Claude wasn't called. |
| `error` / `interrupted` | An exception (an API error, a timeout, a retrieval failure), or Ctrl-C. The exception is raised again after logging. |

The assignment's runs are the public records with status `completed`, for **at least ten different
questions**, each one reviewed by a person. Repeats and failed runs stay in the log; they are part of the
failure-and-fix record. A failed run and its rerun have the same `input`, and different `run_id`s and
timestamps.

### Token accounting

- **No API call attempted** (no passages, a missing key, a retrieval error): `input_tokens` and
  `output_tokens` are `0`, `seconds` is `0`, and `model_called` is `false`.
- **A call began but no usage came back** (an API error, a timeout, Ctrl-C): `model_called` is `true`,
  `api_response_received` is `false`, and the token fields are `null` (unknown, never guessed or shown as 0).
- **A response came back:** every token field is the API's own figure, kept even if a later step fails.
  A usage field the response doesn't include is `null`.
- `input_tokens` counts input that was neither read from nor written to the prompt cache. Cache reads and
  writes are reported separately (`cache_read_input_tokens`, `cache_creation_input_tokens`) because they are
  priced differently. Total input is the sum of the three. The application sets no `cache_control`, so no
  caching is expected.
- `output_tokens` is the billed output total, and **includes the model's internal reasoning** (adaptive
  thinking), which `thinking_tokens` reports on its own. So `output_tokens` is usually much larger than the
  answer text.
- **No hidden retries:** the API client is created with `max_retries=0`, so each request is one API call
  and every call's usage or failure is in the log. Rerunning a failed question is a new, visible request.

### If the log can't be written

The application opens the log for appending before calling Claude. If that fails, the question isn't sent.
If writing the record fails afterwards, the answer is shown but the command exits with an error saying the
run was **not** recorded, and no "Recorded in" line is printed. A successful write is confirmed with
`Recorded in capstone/runs/log.jsonl (run <run_id>)`, and `--json` output includes `run_log`.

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
| `sources` | The retrieved passages: tag, chunk ID, document ID, title, version, file, checksum, page (PDF only), location, designation, heading, similarity, text. The first `top_k` come from the vector search; any after them were added by section reference and also have `added_from` and `reference` ("Section N"). |
| `cited_tags` | The tags the answer cites. |
| `citations` | The cited tags that name a retrieved passage, with their document and location. |
| `unknown_tags` | Cited tags that name no retrieved passage. |
| `warnings` | Notes such as unknown tags, an answer with no citations, or a cut-off answer. |
| `stop_reason`, `usage` | The API's stop reason and token counts (input, output, cache read and write, thinking). |
| `run_log` | Where this request's record was written: `path`, `run_id`, and `public`. |

Nothing is printed and no session starts. The request is logged (see the run log).

## How retrieval works

Each Markdown section, or each section of each PDF page, becomes one chunk. Its indexed text starts with the document title and the section's headings. The chunks are embedded with Chroma's built-in model and stored in a local Chroma database under `index/<collection_id>/`: files on disk, no server. Each collection has its own index, so one collection's passages never appear in another's results. A question retrieves the 6 most similar chunks, which go to Claude as passages tagged `[S1]` to `[S6]`, each with its document, version, location, section and (for the fictional collection) its designation.

**Section references.** A retrieved passage can name another part of its own document, as the copyright guide's Section 1 does for the sections covering each factor. Vector search can miss such a section when its wording is far from the question's. So after the first 6 results, the application makes one pass over their text for explicit "Section N" references and adds the missing sections:
- only from the same document, in the selected collection's own index
- at most 3 chunks in all, in order of first reference, each section once, skipping sections already present
- never recursively: an added passage's own references aren't followed
- an unresolved reference is left alone, and no section text is ever invented

Added passages are tagged `[S7]`, `[S8]`, … with the same citation metadata, so the citation guardrail checks them like any other. In results and in the run log's `sources` they carry `added_from` (the tag of the passage that referenced them). The first 6 results, their order and their tags don't change.

Limits:
- Only the exact form "Section N" is read, not "Sections 2 and 3", "section 3" or "§3".
- A reference naming another document is still looked up in the referring passage's own document.
- PDF passages have page locations, so their references don't resolve.
- Added passages can be unrelated to the question, which means more input tokens and possible distraction.

See [failure-analysis.md](failure-analysis.md).
