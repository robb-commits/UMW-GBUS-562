"""Core of the school document assistant: document collections, PDF and Markdown extraction, chunking,
the Chroma index, retrieval, and the question-answering function. No terminal interaction here: ask.py
is the command line, and other programs (such as the evaluator) import answer_question() and get a dict back.

    from rag import answer_question
    result = answer_question("What does Level 2 mean?")
    result["answer"], result["sources"], result["cited_tags"], result["model_called"]

Collections:
  A collection is a manifest, collection.json, listing its documents (document ID, file, title, version),
  the organization's name, and optionally a designation and notice (for fictional material). The
  collection is chosen in this order, and nothing else is ever used in its place:
    1. use_collection(path), which ask.py --collection calls
    2. the CAPSTONE_COLLECTION environment variable
    3. the default, demo-documents/: the fictional Maple Grove Academy collection
  The path is a folder holding collection.json, or the manifest file itself. A missing or invalid
  manifest, or a missing document, is an error (RagError). There is no fallback to another collection.

How it works:
  1. Each document is read according to its file type:
     - PDF: read page by page with pdfplumber. Whitespace is normalized and lines that wrap mid-paragraph
       are rejoined. A line is a heading if it is short and either mostly bold or clearly larger than the
       document's body text. A table is read with pdfplumber's table extraction, one line per row, and its
       cells are left out of the page's ordinary text, so its columns aren't interleaved or repeated.
     - Markdown: "#" is the document title; "##" and lower headings are sections. Paragraphs are separated
       by blank lines, and each list item is its own paragraph.
  2. Each section on each PDF page, or each Markdown section, becomes a chunk (longer ones are split at
     paragraph breaks). A chunk records its document ID, title, version, file checksum, section heading
     and location: "PDF page N" for a PDF (with page = N), or "Section N" for Markdown (page = None, as
     Markdown has no pages). Its indexed text starts with the title and section heading.
  3. Each collection has its own index under index/<collection_id>/: a local Chroma database (chroma/),
     with Chroma's built-in embedding model, and chunks.jsonl for inspection. The index rebuilds itself
     when the manifest's location or contents, any document's contents, or the extraction code change.
  4. For a question, the TOP_K most similar chunks are sent to Claude as passages tagged [S1], [S2], ...,
     with the system prompt in prompt.txt ({organization} filled in from the manifest). Each passage
     carries the collection's designation, if it has one. Then, in one pass, explicit "Section N" references
     in those passages add up to MAX_REFERENCE_CHUNKS more chunks from the same document (S7, S8, ...; see
     section_references()). The program maps the tags Claude cites back to
     document and location. A valid tag shows where a statement claims to come from; it doesn't show that
     the passage supports the statement.
  5. The output guardrail: if the generated answer cites any tag that names no retrieved passage, the whole
     answer is withheld and WITHHOLD_MESSAGE is released instead (see the guardrail section below).
  6. The run log: answer_question() appends one JSON record per request, successful or not, to
     runs/log.jsonl for the fictional demo collection, or to logs/runs/<collection_id>.jsonl (not in Git)
     for any other collection. See the run log section below.

The API key is read at call time from API-Key.txt in the folder above the repository, and nowhere else.
It is never printed, logged or written to a file.

Source references are read by one shared parser, source_tags(), used by answer_question(), the evaluator
(week-06/evaluate_capstone.py) and the citation guardrail. See SOURCE_REF_GROUP for the supported format
and its limits.
"""

import hashlib
import json
import os
import re
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import anthropic

MODEL = "claude-sonnet-5"  # the course's working configuration (week-06/assistant.py)
MAX_TOKENS = 16000
TOP_K = 6
MAX_CHUNK_CHARS = 1200
EXTRACTOR_VERSION = "3"  # change when extraction or chunking changes, so the index is rebuilt

HERE = Path(__file__).resolve().parent
PROMPT_FILE = HERE / "prompt.txt"
INDEX_ROOT = HERE / "index"  # each collection's index is in INDEX_ROOT / collection_id
DEFAULT_COLLECTION = HERE / "demo-documents"
COLLECTION_ENV = "CAPSTONE_COLLECTION"
MANIFEST_NAME = "collection.json"
KEY_FILE = HERE.parent.parent / "API-Key.txt"  # the folder above the repository; nowhere else

FORMATS = {".pdf": "pdf", ".md": "markdown"}
COLLECTION_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")  # also a valid Chroma collection name
DOC_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*$")
RESERVED_IDS = {"chroma"}  # index/chroma/ holds the index from before collections existed


class RagError(Exception):
    """A problem to report in one line: a bad collection, a missing document or key, an empty question."""


# ---------------------------------------------------------------------------
# Collections and source documents
# ---------------------------------------------------------------------------

def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


_selected: Path | None = None  # set by use_collection(); otherwise the environment variable or the default


def use_collection(path: str | Path) -> dict:
    """Select the collection for this process (a folder holding collection.json, or the manifest file) and
    validate it now. Raises RagError if it is missing or invalid; the previous selection is not kept."""
    global _selected
    _selected = Path(path).expanduser()
    return load_collection()


def selected_path() -> tuple[Path, str]:
    """The selected collection path, and how it was selected."""
    if _selected is not None:
        return _selected, "--collection"
    if COLLECTION_ENV in os.environ:
        value = os.environ[COLLECTION_ENV].strip()
        if not value:
            raise RagError(f"{COLLECTION_ENV} is set but empty. Unset it to use the default collection.")
        return Path(value).expanduser(), COLLECTION_ENV
    return DEFAULT_COLLECTION, "the default"


def _text_field(data: dict, key: str, where: str, *, required: bool = True) -> str | None:
    value = data.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise RagError(f"{where}: \"{key}\" must be a non-empty string.")
    return value.strip()


def load_collection() -> dict:
    """The selected collection: its manifest, validated, with each document's path, format and checksum.

    Returns collection_id, organization, designation (or None), notice (or None), manifest (its resolved
    path), manifest_text, index_dir, and documents: the manifest's entries plus path, format and sha256.
    """
    path, how = selected_path()
    manifest = path / MANIFEST_NAME if path.is_dir() else path
    if not manifest.is_file():
        raise RagError(f"No collection manifest at {manifest} (selected by {how}). "
                       f"Give a folder holding {MANIFEST_NAME}, or the manifest file. See capstone/README.md.")
    where = f"Collection manifest {manifest}"
    text = manifest.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise RagError(f"{where} isn't valid JSON ({e.msg}, line {e.lineno}).") from None
    if not isinstance(data, dict):
        raise RagError(f"{where} must be a JSON object with collection_id, organization and documents.")
    collection_id = _text_field(data, "collection_id", where)
    if not COLLECTION_ID.match(collection_id) or collection_id in RESERVED_IDS:
        raise RagError(f"{where}: collection_id must be 3-63 lowercase letters, digits or hyphens, "
                       f"starting and ending with a letter or digit (and not \"chroma\").")
    organization = _text_field(data, "organization", where)
    designation = _text_field(data, "designation", where, required=False)
    notice = _text_field(data, "notice", where, required=False)
    docs_dir_name = _text_field(data, "documents_dir", where, required=False) or "."
    docs_dir = (manifest.parent / docs_dir_name).resolve()
    if not docs_dir.is_dir():
        raise RagError(f"{where}: documents_dir {docs_dir} is not a folder.")
    entries = data.get("documents")
    if not isinstance(entries, list) or not entries:
        raise RagError(f"{where}: \"documents\" must be a non-empty list.")
    documents, seen = [], set()
    for i, entry in enumerate(entries, 1):
        entry_where = f"{where}, document {i}"
        if not isinstance(entry, dict):
            raise RagError(f"{entry_where} must be a JSON object.")
        doc = dict(entry)
        for key in ("doc_id", "file", "title", "version"):
            doc[key] = _text_field(entry, key, entry_where)
        if not DOC_ID.match(doc["doc_id"]) or doc["doc_id"] in seen:
            raise RagError(f"{entry_where}: doc_id \"{doc['doc_id']}\" must be unique and use only letters, "
                           f"digits and hyphens.")
        seen.add(doc["doc_id"])
        if not isinstance(doc.get("heading_parents", {}), dict):
            raise RagError(f"{entry_where}: heading_parents must be a JSON object.")
        doc_path = docs_dir / doc["file"]
        fmt = FORMATS.get(doc_path.suffix.lower())
        if fmt is None:
            raise RagError(f"{entry_where}: {doc['file']} isn't a supported type ({', '.join(FORMATS)}).")
        if not doc_path.is_file():
            raise RagError(f"Missing source document: {doc_path} (listed in {manifest}). See capstone/README.md.")
        doc.update(path=doc_path, format=fmt, sha256=sha256(doc_path))
        documents.append(doc)
    return {"collection_id": collection_id, "organization": organization, "designation": designation,
            "notice": notice, "manifest": manifest.resolve(), "manifest_text": text,
            "index_dir": INDEX_ROOT / collection_id, "documents": documents}


def load_sources() -> list[dict]:
    """The selected collection's documents (each with its path, format and SHA-256 checksum)."""
    return load_collection()["documents"]


def collection_info(collection: dict) -> dict:
    """The public description of a collection that goes with every answer."""
    return {k: collection[k] for k in ("collection_id", "organization", "designation", "notice")}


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


MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
MD_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d{1,2}\.)\s+")
MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
SECTION_NUMBER = re.compile(r"^(\d+(?:\.\d+)*)\.?\s")
MD_OPENING = "Document notice"  # the heading for text before a Markdown document's first section


def md_inline(text: str) -> str:
    """Plain text from a line of Markdown: links keep their text; bold, italic and code marks go."""
    text = MD_LINK.sub(r"\1", text)
    return normalize(re.sub(r"\*\*|__|`", "", text))


def extract_markdown(source: dict) -> list[dict]:
    """Blocks of text for one Markdown document: {path (headings), paragraphs}, one per section.

    "#" is the document's title (already in the manifest) and starts no section. "##" and lower headings
    are sections, nested by level. Text before the first section (the notice) is its own block."""
    blocks: list[dict] = []
    stack: list[tuple[int, str]] = []
    block, para = None, []

    def end_paragraph() -> None:
        nonlocal block, para
        if not para:
            return
        if block is None:
            block = {"path": [h for _, h in stack], "paragraphs": []}
            blocks.append(block)
        block["paragraphs"].append(join_lines(para))
        para = []

    for raw in source["path"].read_text(encoding="utf-8").splitlines():
        heading = MD_HEADING.match(raw)
        if heading:
            end_paragraph()
            level = len(heading.group(1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            if level > 1:
                stack.append((level, md_inline(heading.group(2))))
            block = None
        elif not raw.strip():
            end_paragraph()
        elif MD_LIST_ITEM.match(raw):
            end_paragraph()
            para = [md_inline(raw)]
        else:
            para.append(md_inline(raw))
    end_paragraph()
    for b in blocks:
        numbers = [m.group(1) for h in b["path"] if (m := SECTION_NUMBER.match(h))]
        b["section_number"] = numbers[-1] if numbers else None
        b["location"] = f"Section {numbers[-1]}" if numbers else (b["path"][-1] if b["path"] else MD_OPENING)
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


def _blocks(source: dict) -> list[dict]:
    """A document's blocks, each with its page (None for Markdown) and its location for citations."""
    if source["format"] == "markdown":
        return [{**b, "page": None} for b in extract_markdown(source)]
    return [{**b, "location": f"PDF page {b['page']}"} for b in extract_document(source)]


def make_chunks(sources: list[dict] | None = None, collection: dict | None = None) -> list[dict]:
    """Every chunk from every source document, with its metadata and indexed text."""
    if sources is None:
        collection = collection or load_collection()
        sources = collection["documents"]
    designation = (collection or {}).get("designation")
    chunks = []
    for source in sources:
        per_place = Counter()
        for block in _blocks(source):
            opening = MD_OPENING if source["format"] == "markdown" else "(opening text, before the first heading)"
            heading = block["path"][-1] if block["path"] else opening
            groups = split_paragraphs(block["paragraphs"])
            if not groups:
                # Keep a heading that is itself a statement ("Report suspected violations ... to: ..."); drop a bare title.
                if len(heading) < 60:
                    continue
                groups = [[heading]]
            if block["page"] is not None:
                place = f"p{block['page']:02d}"
            else:
                place = "s" + "-".join(f"{int(n):02d}" for n in (block["section_number"] or "0").split("."))
            for group in groups:
                per_place[place] += 1
                body = "\n".join(group)
                section_path = " > ".join(block["path"]) or heading
                chunks.append({
                    "chunk_id": f"{source['doc_id']}-{place}-{per_place[place]:02d}",
                    "doc_id": source["doc_id"],
                    "title": source["title"],
                    "version": source["version"],
                    "file": source["file"],
                    "sha256": source["sha256"],
                    "page": block["page"],
                    "location": block["location"],
                    "designation": designation,
                    "heading": heading,
                    "section_path": section_path,
                    "text": body,
                    "index_text": f"{source['title']} — {section_path}\n{body}",
                })
    return chunks


# ---------------------------------------------------------------------------
# The index: one per collection, in INDEX_ROOT / collection_id
# ---------------------------------------------------------------------------

def fingerprint(sources: list[dict], collection: dict | None = None) -> str:
    """Changes when the extraction code, the collection's ID, its manifest's location or contents, or any
    document's contents change, so a stale index is never used."""
    collection = collection or load_collection()
    parts = [EXTRACTOR_VERSION, collection["collection_id"], str(collection["manifest"]),
             collection["manifest_text"]] + [f"{s['doc_id']}:{s['format']}:{s['sha256']}" for s in sources]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def _db(collection: dict):
    import chromadb
    from chromadb.config import Settings

    return chromadb.PersistentClient(path=str(collection["index_dir"] / "chroma"),
                                     settings=Settings(anonymized_telemetry=False))


_handles: dict[tuple[str, str], object] = {}  # (index folder, fingerprint) -> open Chroma collection


def build_index(collection: dict | None = None) -> dict:
    """Extract, chunk and index every document in the collection. Returns a short report."""
    collection = collection or load_collection()
    sources = collection["documents"]
    chunks = make_chunks(sources, collection)
    if not chunks:
        raise RagError(f"No text was extracted from the documents in {collection['manifest']}.")
    name = collection["collection_id"]
    collection["index_dir"].mkdir(parents=True, exist_ok=True)
    db = _db(collection)
    if name in [c.name for c in db.list_collections()]:
        db.delete_collection(name)
    index = db.create_collection(name, configuration={"hnsw": {"space": "cosine"}},
                                 metadata={"fingerprint": fingerprint(sources, collection)})
    keys = ("doc_id", "title", "version", "file", "sha256", "page", "location", "designation", "heading",
            "section_path", "text")
    # Chroma metadata can't hold None: a Markdown chunk has no page, and a collection may have no designation.
    index.add(ids=[c["chunk_id"] for c in chunks], documents=[c["index_text"] for c in chunks],
              metadatas=[{k: c[k] for k in keys if c[k] is not None} for c in chunks])
    with (collection["index_dir"] / "chunks.jsonl").open("w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    _handles.clear()
    return {"collection_id": name, "chunks": len(chunks),
            "documents": {s["doc_id"]: sum(c["doc_id"] == s["doc_id"] for c in chunks) for s in sources}}


def _index(collection: dict):
    """The collection's Chroma index, rebuilt first if it is missing or its fingerprint doesn't match."""
    fp = fingerprint(collection["documents"], collection)
    key = (str(collection["index_dir"]), fp)
    if key not in _handles:
        db = _db(collection)
        name = collection["collection_id"]
        if not (name in [c.name for c in db.list_collections()]
                and (db.get_collection(name).metadata or {}).get("fingerprint") == fp):
            build_index(collection)
            db = _db(collection)
        _handles[key] = db.get_collection(name)
    return _handles[key]


def retrieve(question: str, top_k: int = TOP_K, collection: dict | None = None) -> list[dict]:
    """The top_k chunks most similar to the question, tagged S1, S2, ... in rank order."""
    collection = collection or load_collection()
    res = _index(collection).query(query_texts=[question], n_results=top_k, include=["metadatas", "distances"])
    hits = []
    for rank, (chunk_id, meta, dist) in enumerate(zip(res["ids"][0], res["metadatas"][0], res["distances"][0]), 1):
        hits.append({"tag": f"S{rank}", "rank": rank, "chunk_id": chunk_id, "similarity": round(1 - dist, 4),
                     **{k: meta[k] for k in ("doc_id", "title", "version", "file", "sha256", "location", "heading",
                                             "section_path", "text")},
                     "page": meta.get("page"), "designation": meta.get("designation")})
    return hits


# Section-reference expansion. A retrieved passage may point to another part of its own document ("the nature
# of the work (Section 3)"). Vector search can miss that section when its wording is far from the question's,
# even though the document itself says where the rest of the answer is. After the initial top_k results:
#   - one pass over the initial passages, in rank order, reading explicit "Section N" references in their text;
#     an added passage's own references are never followed (no recursion)
#   - a reference resolves only to chunks of the SAME document, in the selected collection's own index, whose
#     location is "Section N" (Markdown sections). A PDF has page locations, so its references don't resolve.
#   - a section already represented among the initial passages is not added again, and each section is
#     considered once (deduplicated), in order of first reference
#   - at most MAX_REFERENCE_CHUNKS chunks are added in all, in that order; a multi-chunk section is added in
#     chunk-ID order and can be cut short by the limit
#   - an unresolved reference (no such section in that document) is left alone; nothing is ever written in
#     place of a section's text
# Added passages get the next tags (S7, S8, ...), the same citation metadata as any passage, their real
# similarity to the question (computed the same way, for display only), and added_from / reference naming
# the passage and reference that brought them in. The initial results, their order and tags never change.
# Limits: only the exact form "Section N" is read (not "Sections 2 and 3", "section 3" or "§3"), and a
# reference that names another document ("Section 2 of the Assignment Levels document") is still looked up
# in the referring passage's own document.
MAX_REFERENCE_CHUNKS = 3
SECTION_REFERENCE = re.compile(r"\bSection (\d+(?:\.\d+)*)\b")


def section_references(question: str, hits: list[dict], collection: dict,
                       limit: int = MAX_REFERENCE_CHUNKS) -> list[dict]:
    """Chunks to add after the initial hits for the sections those hits explicitly reference (see above)."""
    if not hits or limit <= 0:
        return []
    doc_ids = {d["doc_id"] for d in collection["documents"]}
    present = {(h["doc_id"], h["location"]) for h in hits}
    have = {h["chunk_id"] for h in hits}
    wanted, seen = [], set(present)
    for h in hits:
        if h["doc_id"] not in doc_ids:
            continue
        for number in SECTION_REFERENCE.findall(h["text"]):
            key = (h["doc_id"], f"Section {number}")
            if key not in seen:
                seen.add(key)
                wanted.append((key, h["tag"]))
    if not wanted:
        return []
    index = _index(collection)
    added: list[dict] = []
    for (doc_id, location), from_tag in wanted:
        if len(added) >= limit:
            break
        found = index.get(where={"$and": [{"doc_id": doc_id}, {"location": location}]}, include=["metadatas"])
        ids = sorted(i for i, m in zip(found["ids"], found["metadatas"])
                     if i not in have and m.get("doc_id") == doc_id and m.get("location") == location)
        if not ids:
            continue  # unresolved: left alone
        ids = ids[:limit - len(added)]
        res = index.query(query_texts=[question], ids=ids, n_results=len(ids), include=["metadatas", "distances"])
        scored = {i: (m, d) for i, m, d in zip(res["ids"][0], res["metadatas"][0], res["distances"][0])}
        for chunk_id in ids:
            meta, dist = scored[chunk_id]
            n = len(hits) + len(added) + 1
            added.append({"tag": f"S{n}", "rank": n, "chunk_id": chunk_id, "similarity": round(1 - dist, 4),
                          **{k: meta[k] for k in ("doc_id", "title", "version", "file", "sha256", "location",
                                                  "heading", "section_path", "text")},
                          "page": meta.get("page"), "designation": meta.get("designation"),
                          "added_from": from_tag, "reference": location})
            have.add(chunk_id)
    return added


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
            # No automatic retries: each request is one API call, so a failure is visible and logged rather
            # than retried with usage the log would never see.
            return anthropic.Anthropic(api_key=key, max_retries=0)
    raise RagError(f"Couldn't find your API key. Put it in {KEY_FILE} (the folder above the repository).")


def passages_message(question: str, hits: list[dict]) -> str:
    def attr(v) -> str:
        return str(v).replace('"', "'")

    def where(h: dict) -> str:
        # A PDF passage keeps the attributes it always had; a Markdown passage has a section location instead.
        designation = f'designation="{attr(h["designation"])}" ' if h.get("designation") else ""
        place = f'pdf_page="{h["page"]}"' if h.get("page") is not None else f'location="{attr(h["location"])}"'
        return f"{designation}{place}"

    passages = "\n\n".join(
        f'<passage tag="{h["tag"]}" document="{attr(h["title"])}" version="{attr(h["version"])}" '
        f'{where(h)} section="{attr(h["section_path"])}">\n'
        f'{h["text"].replace("</passage>", "")}\n</passage>'
        for h in hits)
    return f"<passages>\n{passages}\n</passages>\n\n<question>\n{question}\n</question>"


def system_prompt(collection: dict) -> str:
    """prompt.txt with {organization} filled in from the collection's manifest."""
    return PROMPT_FILE.read_text(encoding="utf-8").strip().replace("{organization}", collection["organization"])


def answer_question(question: str, *, client: anthropic.Anthropic | None = None, top_k: int = TOP_K,
                    include_review_details: bool = False, model: str = MODEL) -> dict:
    """Retrieve passages for the question, ask Claude, apply the citation guardrail, write one run-log
    record, and return a dict:

    question, answer (the released answer), empty_answer (Claude returned no text), model, model_called,
    stop_reason, usage (as the API reported it: input_tokens, output_tokens, cache_creation_input_tokens,
    cache_read_input_tokens, thinking_tokens),
    collection    the collection used: collection_id, organization, designation, notice
    withheld      true if the citation guardrail withheld the generated answer; answer is then
                  WITHHOLD_MESSAGE, and model_called stays true (the check runs after generation)
    sources       the retrieved passages: tag, rank, chunk_id, doc_id, title, version, file, sha256, page
                  (None for Markdown), location, designation, heading, section_path, similarity, text;
                  the top_k search results first, then any added by section reference, which also have
                  added_from (the tag of the passage that referenced them) and reference ("Section N")
    cited_tags    tags the released answer cites (read by source_tags()), in order of first appearance
    citations     the released answer's cited tags that name a retrieved passage, with document, page,
                  location, heading
    unknown_tags  the released answer's cited tags that name no retrieved passage (always empty once the
                  guardrail has run: an answer with one is withheld)
    warnings      notes for a reader (a withheld answer, no citations, a cut-off answer)
    run_log       where this request's record was written: path, run_id, public (see the run log section)

    The guardrail always runs. include_review_details controls only access to review details: when it is
    true and an answer was withheld, the result also has generated_answer (the blocked response),
    unavailable_tags and withheld_reason. Ordinary callers leave it false and never receive the blocked text.
    The run log never receives review details, whatever the caller asks for.

    model is the Claude model to call (default MODEL). Only the Week 7 model comparison changes it; every
    other setting of the request stays the same.

    Every request that reaches the collection is logged once, here and nowhere else, whether it succeeds or
    fails: an exception is logged and then raised again. If the record can't be written, RunLogError is
    raised (with the result attached, if there is one): a run is never reported as recorded when it wasn't.
    """
    submitted = question
    question = (question or "").strip()
    if not question:
        raise RagError("The question is empty.")
    collection = load_collection()
    log_path = run_log_path(collection)
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8"):
            pass
    except OSError as e:
        raise RunLogError(f"The run log {display_path(log_path)} can't be written ({safe_error(e)['message']}), "
                          f"so the question wasn't sent.") from None

    run = {"run_id": uuid.uuid4().hex, "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
           "input": submitted, "processed_input": question, "top_k": top_k,
           "collection_id": collection["collection_id"], "collection_fingerprint": None, "prompt_sha256": None}
    state = {"model": model, "model_requested": model, "model_called": False, "api_response_received": False,
             "seconds": 0.0, "usage": None, "stop_reason": None, "sources": []}
    try:
        run["collection_fingerprint"] = fingerprint(collection["documents"], collection)
        system = system_prompt(collection)
        run["prompt_sha256"] = hashlib.sha256(system.encode("utf-8")).hexdigest()
        result = _answer(question, collection, system, client, top_k, include_review_details, state, model)
    except BaseException as e:
        try:
            write_run_record(log_path, run_record(run, state, None, e))
        except Exception as write_error:
            raise RunLogError(f"The request failed ({safe_error(e)['message']}), and the failure was NOT recorded "
                              f"in {display_path(log_path)}: {safe_error(write_error)['message']}") from e
        raise
    try:
        write_run_record(log_path, run_record(run, state, result, None))
    except Exception as e:
        result["run_log"] = None
        raise RunLogError(f"The answer was produced, but this run was NOT recorded in {display_path(log_path)}: "
                          f"{safe_error(e)['message']}", result=result) from None
    result["run_log"] = {"path": display_path(log_path), "run_id": run["run_id"],
                         "public": log_path == PUBLIC_RUN_LOG}
    return result


def _usage(usage) -> dict:
    """The API's usage figures, as reported. A field the response doesn't include is None, never 0."""
    details = getattr(usage, "output_tokens_details", None)
    return {"input_tokens": getattr(usage, "input_tokens", None),
            "output_tokens": getattr(usage, "output_tokens", None),
            "cache_creation_input_tokens": getattr(usage, "cache_creation_input_tokens", None),
            "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", None),
            "thinking_tokens": getattr(details, "thinking_tokens", None) if details is not None else None}


def _answer(question: str, collection: dict, system: str, client, top_k: int, include_review_details: bool,
            state: dict, model: str = MODEL) -> dict:
    """The work of answer_question(). It records what it measures in `state` as it goes, so a failure part
    way through still leaves the measurements already taken (the time spent, the usage reported)."""
    result = {"question": question, "answer": "", "empty_answer": False, "model": model, "model_called": False,
              "stop_reason": None, "collection": collection_info(collection), "withheld": False,
              "usage": None, "sources": [], "cited_tags": [], "citations": [], "unknown_tags": [], "warnings": []}
    hits = retrieve(question, top_k, collection)
    hits += section_references(question, hits, collection)
    result["sources"] = hits
    state["sources"] = [{**{k: h[k] for k in ("tag", "chunk_id", "doc_id", "location")},
                         **({"added_from": h["added_from"]} if h.get("added_from") else {})} for h in hits]
    if not hits:
        result["answer"] = "No passages were retrieved, so the question wasn't sent to Claude."
        result["warnings"].append("No passages were retrieved.")
        return result

    client = client or load_client()
    state["model_called"] = True  # from here on, an API call has been attempted
    start = time.perf_counter()
    try:
        response = client.messages.create(
            model=model,
            max_tokens=MAX_TOKENS,
            system=system,
            thinking={"type": "adaptive"},
            messages=[{"role": "user", "content": passages_message(question, hits)}],
        )
    finally:
        state["seconds"] += time.perf_counter() - start
    state["api_response_received"] = True
    state["model"] = response.model
    state["stop_reason"] = response.stop_reason
    state["usage"] = _usage(response.usage)
    result["model_called"] = True
    result["model"] = response.model
    result["stop_reason"] = response.stop_reason
    result["usage"] = dict(state["usage"])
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
                                                                    "location", "heading")}}
                           for t in tags if t in by_tag]
    result["unknown_tags"] = [t for t in tags if t not in by_tag]
    if result["unknown_tags"]:
        result["warnings"].append(f"The answer cites tags that name no retrieved passage: "
                                  f"{', '.join(result['unknown_tags'])}.")
    if not tags and not result["withheld"]:
        result["warnings"].append("The answer cites no source tags.")
    return result


# ---------------------------------------------------------------------------
# Run log: one JSON line per request, written only by answer_question()
# ---------------------------------------------------------------------------
# The public log, capstone/runs/log.jsonl, is tracked in Git and takes only requests to the fictional demo
# collection: the manifest must be capstone/demo-documents/collection.json AND every document must resolve
# inside capstone/demo-documents/. If that manifest lists a document outside the folder, the request is
# refused before anything runs. Every other collection (an authorized school collection, a copy of the demo
# elsewhere, a test collection) is logged privately in capstone/logs/runs/<collection_id>.jsonl, which Git
# ignores.
#
# status describes how the request ran, not whether the answer is right; that takes human review:
#   completed       Claude's response finished normally (end_turn or stop_sequence) with text, and the
#                   answer, or the guardrail's fixed message, was released. A refusal Claude wrote is completed.
#   truncated       the response was cut off at max_tokens
#   api_refusal     the API stopped the response with stop_reason "refusal" (its safety system), so the text,
#                   if any, may be partial
#   empty_response  the response had no text
#   incomplete      any other stop reason
#   no_model_call   no passages were retrieved, so Claude wasn't called
#   error           an exception; interrupted: Ctrl-C
#
# Token fields: when no API call was attempted they are 0 and seconds is 0. Once a call has begun
# (model_called true) they are the API's own figures, or null if no usage came back (api_response_received
# false). input_tokens excludes cache reads and writes, which are separate fields (none are expected: the app
# sets no cache_control). output_tokens is the billed total and includes adaptive-thinking tokens, also given
# alone as thinking_tokens.

PUBLIC_RUN_LOG = HERE / "runs" / "log.jsonl"
PRIVATE_RUN_LOG_DIR = HERE / "logs" / "runs"
SECRET_TEXT = re.compile(r"sk-ant-[A-Za-z0-9_\-]+|(?:x-api-key|authorization)\s*[:=]\s*\S+|Bearer\s+\S+", re.I)


class RunLogError(RagError):
    """The run log couldn't be written. `result` is the answer, if one was produced before the failure."""

    def __init__(self, message: str, result: dict | None = None):
        super().__init__(message)
        self.result = result


def display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(HERE.parent))
    except ValueError:
        return str(path)


def run_log_path(collection: dict) -> Path:
    """The public log for the fictional demo collection, a private log for any other. A demo manifest that
    lists documents outside the demo folder is an error: it never reaches the public log."""
    demo_dir = DEFAULT_COLLECTION.resolve()
    if collection["manifest"] != (demo_dir / MANIFEST_NAME).resolve():
        return PRIVATE_RUN_LOG_DIR / f"{collection['collection_id']}.jsonl"
    outside = [d["file"] for d in collection["documents"] if not d["path"].resolve().is_relative_to(demo_dir)]
    if outside:
        raise RagError(f"The demo manifest lists documents outside capstone/demo-documents/ ({', '.join(outside)}). "
                       f"The public run log accepts only the fictional demo documents, so nothing was run.")
    return PUBLIC_RUN_LOG


def safe_error(e: BaseException) -> dict:
    """An error description for logs and screens: its type, and its message with anything that looks like a
    credential removed. API errors give their status code, error type and request ID, never headers."""
    error = {"type": type(e).__name__}
    if isinstance(e, anthropic.APIStatusError):
        body = e.body if isinstance(e.body, dict) else {}
        api_error = body.get("error") if isinstance(body.get("error"), dict) else {}
        error.update(status_code=e.status_code, api_error_type=api_error.get("type"),
                     request_id=getattr(e, "request_id", None))
        message = api_error.get("message") or f"HTTP {e.status_code}"
    elif isinstance(e, anthropic.APIError):
        message = getattr(e, "message", "") or type(e).__name__
    elif isinstance(e, KeyboardInterrupt):
        message = "Interrupted (Ctrl-C)."
    else:
        message = str(e) or type(e).__name__
    error["message"] = SECRET_TEXT.sub("[redacted]", str(message))[:500]
    return error


def run_record(run: dict, state: dict, result: dict | None, error: BaseException | None) -> dict:
    """One log record. The seven assignment fields come first. Built from public fields only: a withheld
    answer is logged as the fixed message, never as the blocked text."""
    called, usage = state["model_called"], state["usage"]

    def tokens(key: str):
        if not called:
            return 0  # no API call was attempted
        return usage.get(key) if usage else None  # attempted: the API's figure, or unknown

    if error is not None:
        status = "interrupted" if isinstance(error, KeyboardInterrupt) else "error"
    elif not called:
        status = "no_model_call"
    elif state["stop_reason"] == "max_tokens":
        status = "truncated"
    elif state["stop_reason"] == "refusal":
        status = "api_refusal"
    elif result["empty_answer"]:
        status = "empty_response"
    elif state["stop_reason"] in ("end_turn", "stop_sequence"):
        status = "completed"
    else:
        status = "incomplete"
    return {
        "timestamp": run["timestamp"],
        "model": state["model"],
        "input": run["input"],
        "output": result["answer"] if result else None,
        "input_tokens": tokens("input_tokens"),
        "output_tokens": tokens("output_tokens"),
        "seconds": round(state["seconds"], 3),
        "run_id": run["run_id"],
        "status": status,
        "error": safe_error(error) if error is not None else None,
        "processed_input": run["processed_input"],
        "model_requested": state.get("model_requested", MODEL),
        "model_called": called,
        "api_response_received": state["api_response_received"],
        "stop_reason": state["stop_reason"],
        "withheld": result["withheld"] if result else None,
        "cache_creation_input_tokens": tokens("cache_creation_input_tokens"),
        "cache_read_input_tokens": tokens("cache_read_input_tokens"),
        "thinking_tokens": tokens("thinking_tokens"),
        "collection_id": run["collection_id"],
        "collection_fingerprint": run["collection_fingerprint"],
        "prompt_sha256": run["prompt_sha256"],
        "top_k": run["top_k"],
        "sources": state["sources"],
        "cited_tags": result["cited_tags"] if result else [],
    }


def write_run_record(path: Path, record: dict) -> None:
    """Append one line and flush it to disk. Any failure raises; nothing is reported as recorded until then."""
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with path.open("a", encoding="utf-8") as f:
        f.write(line)
        f.flush()
        os.fsync(f.fileno())
