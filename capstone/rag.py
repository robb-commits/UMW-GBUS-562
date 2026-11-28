"""Core of the FCS document assistant: PDF extraction, chunking, the Chroma index, retrieval, and the
question-answering function. No terminal interaction here: ask.py is the command line, and other
programs (such as a later evaluator) import answer_question() and get a dict back.

    from rag import answer_question
    result = answer_question("What does level 2 usage mean?")
    result["answer"], result["sources"], result["cited_tags"], result["model_called"]

How it works:
  1. Each PDF in source-pdfs/ (listed in sources.json, with its document ID, title and version) is read
     page by page with pdfplumber. Whitespace is normalized and lines that wrap mid-paragraph are
     rejoined. A line is a heading if it is short and either mostly bold or clearly larger than the
     document's body text. A table is read with pdfplumber's table extraction, one line per row, and
     its cells are left out of the page's ordinary text, so its columns aren't interleaved or repeated.
  2. Each section on each page becomes a chunk (longer ones are split at paragraph breaks), so every
     chunk has one PDF page to cite. A chunk records its document ID, title, version, file checksum,
     PDF page and section heading. Its indexed text starts with the title and section heading.
  3. The chunks are stored in a local Chroma database (index/chroma/) with Chroma's built-in embedding
     model, and written to index/chunks.jsonl for inspection. The index rebuilds itself when the PDFs,
     sources.json or the extraction code version change.
  4. For a question, the TOP_K most similar chunks are sent to Claude as passages tagged [S1], [S2], ...,
     with the system prompt in prompt.txt. The program maps the tags Claude cites back to document and
     page. A valid tag shows where a statement claims to come from; it doesn't show that the passage
     supports the statement.
  5. The output guardrail: if the generated answer cites any tag that names no retrieved passage, the whole
     answer is withheld and WITHHOLD_MESSAGE is released instead (see the guardrail section below).

The API key is read at call time from API-Key.txt in the folder above the repository, and nowhere else.
It is never printed, logged or written to a file.

Source references are read by one shared parser, source_tags(), used by answer_question(), the evaluator
(week-06/evaluate_capstone.py) and the later citation guardrail. See SOURCE_REF_GROUP for the supported format
and its limits.
"""

import hashlib
import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

import anthropic

MODEL = "claude-sonnet-5"  # the course's working configuration (week-06/assistant.py)
MAX_TOKENS = 16000
TOP_K = 6
MAX_CHUNK_CHARS = 1200
EXTRACTOR_VERSION = "2"  # change when extraction or chunking changes, so the index is rebuilt

HERE = Path(__file__).resolve().parent
PDF_DIR = HERE / "source-pdfs"
SOURCES_FILE = HERE / "sources.json"
PROMPT_FILE = HERE / "prompt.txt"
INDEX_DIR = HERE / "index"
CHROMA_DIR = INDEX_DIR / "chroma"
CHUNKS_FILE = INDEX_DIR / "chunks.jsonl"
COLLECTION = "fcs-documents"
KEY_FILE = HERE.parent.parent / "API-Key.txt"  # the folder above the repository; nowhere else


class RagError(Exception):
    """A problem to report in one line: a missing PDF, a missing key, an empty question."""


# ---------------------------------------------------------------------------
# Source documents
# ---------------------------------------------------------------------------

def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_sources() -> list[dict]:
    """sources.json, with each PDF's path and SHA-256 checksum added. Every listed PDF must exist."""
    sources = json.loads(SOURCES_FILE.read_text(encoding="utf-8"))
    for s in sources:
        path = PDF_DIR / s["file"]
        if not path.is_file():
            raise RagError(f"Missing source PDF: {path.relative_to(HERE.parent)}. See capstone/README.md.")
        s["path"] = path
        s["sha256"] = sha256(path)
    return sources


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------

SPACES = re.compile(r"[ \t  -​  　]+")
LIST_ITEM = re.compile(r"^([●○•▪◦■]|\d{1,2}\.|[a-z]\.)\s")
URL_END = re.compile(r"https?://\S+$")


def normalize(text: str) -> str:
    """Collapse runs of spaces, tabs and special spaces to one space, and drop soft hyphens."""
    return SPACES.sub(" ", text.replace("­", "")).strip()


def join_lines(parts: list[str]) -> str:
    """Rejoin text that wrapped across lines: a word ending in a hyphen or a URL continues directly."""
    out = ""
    for p in (normalize(p) for p in parts):
        if not p:
            continue
        if not out:
            out = p
        elif out.endswith(("-", "/")) or (URL_END.search(out) and " " not in p):
            out += p
        else:
            out += " " + p
    return out


def page_lines(page) -> list[dict]:
    """The page's text lines outside any table, then one pseudo-line per table row, in reading order."""
    tables = page.find_tables()
    boxes = [t.bbox for t in tables]

    def outside_tables(obj) -> bool:
        if "x0" not in obj or "top" not in obj:
            return True
        x, y = (obj["x0"] + obj["x1"]) / 2, (obj["top"] + obj["bottom"]) / 2
        return not any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in boxes)

    text_page = page.filter(outside_tables) if boxes else page
    lines = []
    for ln in text_page.extract_text_lines(return_chars=True):
        chars = [c for c in ln["chars"] if c["text"].strip()]
        text = normalize(ln["text"])
        if not chars or not text:
            continue
        lines.append({
            "kind": "line", "text": text, "top": ln["top"], "bottom": ln["bottom"],
            "size": Counter(round(c["size"], 1) for c in chars).most_common(1)[0][0],
            "bold": sum("bold" in c["fontname"].lower() for c in chars) / len(chars),
            "chars": len(chars),
        })
    for table in tables:
        rows = table.extract()
        if not rows:
            continue
        # A header cell left empty belongs to the merged header cell before it ("Level of Use" spans two).
        headers, last = [], ""
        for cell in rows[0]:
            last = join_lines((cell or "").splitlines()) or last
            headers.append(last)
        for i, row in enumerate(rows[1:], 1):
            fields: dict[str, list[str]] = {}
            for header, cell in zip(headers, row):
                value = join_lines((cell or "").splitlines())
                if value:
                    fields.setdefault(header, []).append(value)
            if fields:
                top = table.rows[i].bbox[1] if i < len(table.rows) else table.bbox[1] + i
                text = " | ".join(f"{h}: {' '.join(v)}" for h, v in fields.items())
                lines.append({"kind": "row", "text": text, "top": top, "bottom": top})
    return sorted(lines, key=lambda l: l["top"])


def is_heading(line: dict, body_size: float) -> bool:
    return (line["kind"] == "line" and not line.get("sentence") and len(line["text"]) <= 120
            and not LIST_ITEM.match(line["text"]) and (line["size"] >= body_size * 1.15 or line["bold"] >= 0.8))


def mark_bold_sentences(lines: list[dict], body_size: float) -> None:
    """A run of heading-styled lines that reads as a sentence (ends with a period) is body text, not a
    heading: e.g. the copyright policy's bold "Further questions ... should be directed to the librarian ..."."""
    i = 0
    while i < len(lines):
        if not is_heading(lines[i], body_size):
            i += 1
            continue
        j = i
        while (j + 1 < len(lines) and is_heading(lines[j + 1], body_size)
               and lines[j + 1]["size"] == lines[i]["size"]
               and lines[j + 1]["top"] - lines[j]["bottom"] < lines[i]["size"]):
            j += 1
        if join_lines([l["text"] for l in lines[i:j + 1]]).endswith("."):
            for l in lines[i:j + 1]:
                l["sentence"] = True
        i = j + 1


def extract_document(source: dict) -> list[dict]:
    """Blocks of text for one PDF: {page, path (headings), paragraphs}, one per section per page."""
    import pdfplumber

    with pdfplumber.open(source["path"]) as pdf:
        pages = [(n, page_lines(p)) for n, p in enumerate(pdf.pages, 1)]

    sizes = Counter()
    for _, lines in pages:
        for l in lines:
            if l["kind"] == "line":
                sizes[l["size"]] += l["chars"]
    body = sizes.most_common(1)[0][0] if sizes else 11.0
    gaps = Counter()
    for _, lines in pages:
        text_lines = [l for l in lines if l["kind"] == "line"]
        for a, b in zip(text_lines, text_lines[1:]):
            if b["top"] - a["bottom"] > 0:
                gaps[round(b["top"] - a["bottom"])] += 1
    para_gap = gaps.most_common(1)[0][0] * 1.6 if gaps else 999
    for _, lines in pages:
        mark_bold_sentences(lines, body)

    parents = source.get("heading_parents", {})  # heading text -> the heading it belongs under
    blocks: list[dict] = []
    part = ""  # a cover page's title ("Teacher One-Pager"), kept as the top of later headings
    stack: list[tuple[float, str]] = []  # open headings, largest first, as (size, text)
    for page_no, lines in pages:
        if not lines:
            continue
        # A cover page: nothing but one short heading.
        if len(lines) == 1 and is_heading(lines[0], body) and len(lines[0]["text"]) <= 40:
            part, stack = lines[0]["text"], []
            continue
        block = None
        prev = None
        for line in lines:
            if is_heading(line, body):
                # A heading that wraps onto a second line in the same style continues the same heading.
                if (prev is not None and stack and is_heading(prev, body) and line["size"] == prev["size"]
                        and abs(line["bold"] - prev["bold"]) < 0.2 and line["top"] - prev["bottom"] < line["size"]):
                    stack[-1] = (stack[-1][0], join_lines([stack[-1][1], line["text"]]))
                else:
                    parent = parents.get(line["text"])
                    if parent in [h for _, h in stack]:
                        # sources.json names this heading's parent: the PDF styles it like a lower-level heading.
                        while stack[-1][1] != parent:
                            stack.pop()
                    else:
                        while stack and stack[-1][0] <= line["size"] + 0.05:
                            stack.pop()
                    stack.append((line["size"], line["text"]))
                    block = None
                prev = line
                continue
            path = ([part] if part else []) + [h for _, h in stack]
            if block is None or block["path"] != path:
                block = {"page": page_no, "path": path, "paragraphs": []}
                blocks.append(block)
            paras = block["paragraphs"]
            new_paragraph = (not paras or line["kind"] == "row" or prev is None or prev["kind"] == "row"
                             or LIST_ITEM.match(line["text"]) or line["top"] - prev["bottom"] > para_gap)
            if new_paragraph:
                paras.append(line["text"])
            else:
                paras[-1] = join_lines([paras[-1], line["text"]])
            prev = line
        # A heading with no text after it on this page (a bold sentence, or a heading at the page's foot).
        if block is None and stack:
            blocks.append({"page": page_no, "path": ([part] if part else []) + [h for _, h in stack],
                           "paragraphs": [], "heading_only": True})
        block = None  # chunks never cross a page boundary
    return blocks


def split_paragraphs(paragraphs: list[str], limit: int = MAX_CHUNK_CHARS) -> list[list[str]]:
    """Group paragraphs into pieces of at most about `limit` characters, splitting overlong ones at sentences."""
    pieces: list[str] = []
    for p in paragraphs:
        if len(p) <= limit:
            pieces.append(p)
            continue
        sentence, current = re.split(r"(?<=[.!?])\s+", p), ""
        for s in sentence:
            if current and len(current) + len(s) + 1 > limit:
                pieces.append(current)
                current = s
            else:
                current = f"{current} {s}".strip()
        if current:
            pieces.append(current)
    groups, current, size = [], [], 0
    for p in pieces:
        if current and size + len(p) + 1 > limit:
            groups.append(current)
            current, size = [], 0
        current.append(p)
        size += len(p) + 1
    if current:
        groups.append(current)
    return groups


def make_chunks(sources: list[dict] | None = None) -> list[dict]:
    """Every chunk from every source PDF, with its metadata and indexed text."""
    chunks = []
    for source in sources or load_sources():
        per_page = Counter()
        for block in extract_document(source):
            heading = block["path"][-1] if block["path"] else "(opening text, before the first heading)"
            groups = split_paragraphs(block["paragraphs"])
            if not groups:
                # Keep a heading that is itself a statement ("Report suspected violations ... to: ..."); drop a bare title.
                if len(heading) < 60:
                    continue
                groups = [[heading]]
            for group in groups:
                per_page[block["page"]] += 1
                body = "\n".join(group)
                section_path = " > ".join(block["path"]) or heading
                chunks.append({
                    "chunk_id": f"{source['doc_id']}-p{block['page']:02d}-{per_page[block['page']]:02d}",
                    "doc_id": source["doc_id"],
                    "title": source["title"],
                    "version": source["version"],
                    "file": source["file"],
                    "sha256": source["sha256"],
                    "page": block["page"],
                    "heading": heading,
                    "section_path": section_path,
                    "text": body,
                    "index_text": f"{source['title']} — {section_path}\n{body}",
                })
    return chunks


# ---------------------------------------------------------------------------
# The index
# ---------------------------------------------------------------------------

def fingerprint(sources: list[dict]) -> str:
    parts = [EXTRACTOR_VERSION, SOURCES_FILE.read_text(encoding="utf-8")] + [s["sha256"] for s in sources]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def _db():
    import chromadb
    from chromadb.config import Settings

    return chromadb.PersistentClient(path=str(CHROMA_DIR), settings=Settings(anonymized_telemetry=False))


def build_index() -> dict:
    """Extract, chunk and index every source PDF. Returns a short report."""
    sources = load_sources()
    chunks = make_chunks(sources)
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    db = _db()
    if COLLECTION in [c.name for c in db.list_collections()]:
        db.delete_collection(COLLECTION)
    collection = db.create_collection(COLLECTION, configuration={"hnsw": {"space": "cosine"}},
                                      metadata={"fingerprint": fingerprint(sources)})
    keys = ("doc_id", "title", "version", "file", "sha256", "page", "heading", "section_path")
    collection.add(ids=[c["chunk_id"] for c in chunks], documents=[c["index_text"] for c in chunks],
                   metadatas=[{**{k: c[k] for k in keys}, "text": c["text"]} for c in chunks])
    with CHUNKS_FILE.open("w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    _collection.cache_clear()
    return {"chunks": len(chunks), "documents": {s["doc_id"]: sum(c["doc_id"] == s["doc_id"] for c in chunks)
                                                  for s in sources}}


@lru_cache(maxsize=1)
def _collection():
    sources = load_sources()
    db = _db()
    if COLLECTION in [c.name for c in db.list_collections()]:
        collection = db.get_collection(COLLECTION)
        if (collection.metadata or {}).get("fingerprint") == fingerprint(sources):
            return collection
    build_index()
    return _db().get_collection(COLLECTION)


def retrieve(question: str, top_k: int = TOP_K) -> list[dict]:
    """The top_k chunks most similar to the question, tagged S1, S2, ... in rank order."""
    res = _collection().query(query_texts=[question], n_results=top_k, include=["metadatas", "distances"])
    hits = []
    for rank, (chunk_id, meta, dist) in enumerate(zip(res["ids"][0], res["metadatas"][0], res["distances"][0]), 1):
        hits.append({"tag": f"S{rank}", "rank": rank, "chunk_id": chunk_id, "similarity": round(1 - dist, 4),
                     **{k: meta[k] for k in ("doc_id", "title", "version", "file", "sha256", "page", "heading",
                                             "section_path", "text")}})
    return hits


# ---------------------------------------------------------------------------
# Answering
# ---------------------------------------------------------------------------

# The supported source-reference format, shared by answer_question(), the evaluator and the later guardrail:
# square brackets holding one or more S-number tags separated by commas, in any capitalization, with spaces
# allowed. [S1], [s3], [S1, S999] and [ S2 ,S4 ] are recognized; [S1][S3] is two groups. Each tag is
# normalized to "S" plus its number, so [s01] is S1.
# Limitation: other ways of naming a source are NOT detected, for example (S999), a bare S999, [Source 999],
# [S1-S3] or [S1–S3] ranges, [S1; S2], [S1 and S2], full-width brackets 【S1】, footnotes, or URLs.
SOURCE_REF_GROUP = re.compile(r"\[\s*S\d+(?:\s*,\s*S\d+)*\s*\]", re.IGNORECASE)
SOURCE_REF_TAG = re.compile(r"S(\d+)", re.IGNORECASE)


def source_tags(text: str) -> list[str]:
    """Normalized tags in the supported format ("S1", "S999"), each once, in order of first appearance."""
    seen: list[str] = []
    for group in SOURCE_REF_GROUP.findall(text or ""):
        for number in SOURCE_REF_TAG.findall(group):
            tag = f"S{int(number)}"
            if tag not in seen:
                seen.append(tag)
    return seen


def unavailable_tags(text: str, available: list[str] | set[str]) -> list[str]:
    """Tags in the supported format that name no available passage, in order of first appearance."""
    available = set(available)
    return [t for t in source_tags(text) if t not in available]


cited_tags = source_tags  # the name answer_question() and earlier code use


# ---------------------------------------------------------------------------
# Output guardrail: unavailable source references
# ---------------------------------------------------------------------------
# After Claude generates an answer and before it is released, every source tag in the supported format
# (see SOURCE_REF_GROUP) is checked against the tags of the retrieved passages. If any tag names no retrieved
# passage, the whole answer is withheld and WITHHOLD_MESSAGE is released instead. The rule is strict on
# purpose: a refusal that merely repeats an unavailable tag ("I can't cite [S999]") is withheld too, a known
# false alarm. The guardrail does not establish factual accuracy, does not detect source references in other
# formats, and does not require citations, so a missing-information reply with no tags is released.

WITHHOLD_MESSAGE = ("This answer included an unavailable source reference and could not be displayed. "
                    "Please consult the source documents or contact your administrator.")

# Review details, returned only to a caller that asks for them (the evaluator): never shown to ordinary users.
REVIEW_FIELDS = ("generated_answer", "unavailable_tags", "withheld_reason")


def public_result(result: dict) -> dict:
    """A copy of an answer_question() result without the private review fields, for ordinary output."""
    return {k: v for k, v in result.items() if k not in REVIEW_FIELDS}


def load_client() -> anthropic.Anthropic:
    if KEY_FILE.is_file():
        key = KEY_FILE.read_text(encoding="utf-8").strip()
        if key:
            return anthropic.Anthropic(api_key=key)
    raise RagError(f"Couldn't find your API key. Put it in {KEY_FILE} (the folder above the repository).")


def passages_message(question: str, hits: list[dict]) -> str:
    def attr(v) -> str:
        return str(v).replace('"', "'")

    passages = "\n\n".join(
        f'<passage tag="{h["tag"]}" document="{attr(h["title"])}" version="{attr(h["version"])}" '
        f'pdf_page="{h["page"]}" section="{attr(h["section_path"])}">\n'
        f'{h["text"].replace("</passage>", "")}\n</passage>'
        for h in hits)
    return f"<passages>\n{passages}\n</passages>\n\n<question>\n{question}\n</question>"


def answer_question(question: str, *, client: anthropic.Anthropic | None = None, top_k: int = TOP_K,
                    include_review_details: bool = False) -> dict:
    """Retrieve passages for the question, ask Claude, apply the citation guardrail, and return a dict:

    question, answer (the released answer), empty_answer (Claude returned no text), model, model_called,
    stop_reason, usage,
    withheld      true if the citation guardrail withheld the generated answer; answer is then
                  WITHHOLD_MESSAGE, and model_called stays true (the check runs after generation)
    sources       the retrieved passages: tag, rank, chunk_id, doc_id, title, version, file, sha256, page,
                  heading, section_path, similarity, text
    cited_tags    tags the released answer cites (read by source_tags()), in order of first appearance
    citations     the released answer's cited tags that name a retrieved passage, with document, page, heading
    unknown_tags  the released answer's cited tags that name no retrieved passage (always empty once the
                  guardrail has run: an answer with one is withheld)
    warnings      notes for a reader (a withheld answer, no citations, a cut-off answer)

    The guardrail always runs. include_review_details controls only access to review details: when it is
    true and an answer was withheld, the result also has generated_answer (the blocked response),
    unavailable_tags and withheld_reason. Ordinary callers leave it false and never receive the blocked text.
    """
    question = (question or "").strip()
    if not question:
        raise RagError("The question is empty.")
    result = {"question": question, "answer": "", "empty_answer": False, "model": MODEL, "model_called": False,
              "stop_reason": None, "withheld": False,
              "usage": None, "sources": [], "cited_tags": [], "citations": [], "unknown_tags": [], "warnings": []}
    hits = retrieve(question, top_k)
    result["sources"] = hits
    if not hits:
        result["answer"] = "No passages were retrieved, so the question wasn't sent to Claude."
        result["warnings"].append("No passages were retrieved.")
        return result

    client = client or load_client()
    response = client.messages.create(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        system=PROMPT_FILE.read_text(encoding="utf-8").strip(),
        thinking={"type": "adaptive"},
        messages=[{"role": "user", "content": passages_message(question, hits)}],
    )
    result["model_called"] = True
    result["model"] = response.model
    result["stop_reason"] = response.stop_reason
    result["usage"] = {"input_tokens": response.usage.input_tokens, "output_tokens": response.usage.output_tokens}
    text = "\n".join(b.text for b in response.content if b.type == "text").strip()
    if response.stop_reason == "refusal":
        result["warnings"].append("Claude declined to answer.")
    if response.stop_reason == "max_tokens":
        result["warnings"].append("The answer was cut off at the length limit.")
    result["empty_answer"] = not text

    # The citation guardrail: after generation, before release.
    blocked = unavailable_tags(text, [h["tag"] for h in hits])
    if blocked:
        result["withheld"] = True
        released = WITHHOLD_MESSAGE
        result["warnings"].append("The citation guardrail withheld the generated answer.")
        if include_review_details:
            result["generated_answer"] = text
            result["unavailable_tags"] = blocked
            result["withheld_reason"] = (f"The generated answer cited source tags that name no retrieved passage: "
                                         f"{', '.join(blocked)}.")
    else:
        released = text or f"(Claude returned no text; stop reason: {response.stop_reason})"
    result["answer"] = released

    # Citation metadata describes the released answer, never a withheld one.
    by_tag = {h["tag"]: h for h in hits}
    tags = source_tags(released)
    result["cited_tags"] = tags
    result["citations"] = [{"tag": t, **{k: by_tag[t][k] for k in ("chunk_id", "doc_id", "title", "version", "page",
                                                                    "heading")}}
                           for t in tags if t in by_tag]
    result["unknown_tags"] = [t for t in tags if t not in by_tag]
    if result["unknown_tags"]:
        result["warnings"].append(f"The answer cites tags that name no retrieved passage: "
                                  f"{', '.join(result['unknown_tags'])}.")
    if not tags and not result["withheld"]:
        result["warnings"].append("The answer cites no source tags.")
    return result
