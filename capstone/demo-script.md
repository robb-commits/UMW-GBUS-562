# Demo Script (about 4 minutes)

This is a narrated walkthrough of the capstone prototype. It uses only saved results. Every answer shown comes from the run log, `capstone/runs/log.jsonl`, so recording it makes no API calls and costs nothing. Run all commands from the top of the repository.

None of these commands contact Claude:
- **Show a logged run:** `grep <run_id> capstone/runs/log.jsonl | .venv/bin/python -m json.tool`. This prints the record as it is, and changes nothing.
- **Show a document section:** `.venv/bin/python capstone/ask.py --show-chunks <doc>:<section>`. This prints the collection notice and the extracted text.

Don't type a question into `ask.py` during the recording. Each question is a billed API call and adds a new record to the tracked log.

---

## 1. The problem and the fictional-data notice (0:00–0:35)

**On screen:**
- `capstone/README.md`, the **What It Does** section and the fictional-data notice.
- Then run `.venv/bin/python capstone/ask.py --show-chunks mga-ai-levels:4` and point to the "Notice:" line at the top.

**Say:**
> Teachers and staff are regularly asked how the school's AI and copyright policies apply. Sometimes a student is waiting for the answer. Finding it means searching long policy documents section by section. My capstone is a reference assistant for faculty and staff. Students come up in the policies, and questions about what students must do are in scope, but staff are the intended users. There's no login in this prototype, so it doesn't restrict who can use it. Everything you'll see uses Maple Grove Academy, a fictional school. I wrote its three policy documents for this demo, and every passage and answer is labeled as fictional.

## 2. How it works: RAG and prompting (0:35–1:10)

**On screen:**
- `capstone/architecture.svg`, shown under **Demo** in the README.
- Briefly, `capstone/prompt.txt`.

**Say:**
> The assistant uses retrieval-augmented generation. The documents are split into sections and stored in Chroma, a local vector database. A question retrieves the six most similar passages, plus at most three sections those passages refer to by number. Claude gets those passages with tags like S1 and S2. The system prompt tells it to answer only from the passages, to cite a tag for every statement, and to say so when the passages don't answer the question.

## 3. A useful answer with citations (1:10–1:50)

**On screen:**
- Run `grep 1999ee717ada4ec39bd3951809fd8c93 capstone/runs/log.jsonl | .venv/bin/python -m json.tool`.
- Highlight `input`, `output`, `cited_tags` and the first entry in `sources`, S1: `mga-ai-levels`, Section 4.
- Then run `.venv/bin/python capstone/ask.py --show-chunks mga-ai-levels:4` and highlight the "Documentation:" line.

**Say:**
> Here's a real run from December 6th. A teacher asked: "As a teacher, what documentation should I require when students use AI for editing at Level 3?" The answer lists three things: the student's original draft, the revised version, and a brief explanation of the changes the student accepted. It cites S1. The log shows that S1 is Section 4 of the Assignment Levels guide, and that section's documentation line names those same three items. That's how a staff member checks an answer: follow the citation to the section.

## 4. The failure and the fix (1:50–2:50)

**On screen:**
- Run `grep 798b4c0c031d4f15b99ec0ae070e6a39 capstone/runs/log.jsonl | .venv/bin/python -m json.tool`. Highlight the `timestamp`, the "Nature of the work" line in `output`, and that `sources` has no copyright Section 3.
- Run `.venv/bin/python capstone/ask.py --show-chunks mga-copyright:1` and highlight "the nature of the work (Section 3)".
- Run `grep f2f89a7f2c9a4b94b2a4f9859d0f6379 capstone/runs/log.jsonl | .venv/bin/python -m json.tool`. Highlight the two Factor 2 questions in `output` and the S7 entry in `sources` with `"added_from": "S1"`.
- Optionally show `capstone/failure-analysis.md`.

**Say:**
> This run, from December 3rd, asked which questions decide whether a use is fair use. The guide has four factors. The answer covered three of them, but for Factor 2, the nature of the work, it said the questions weren't in the retrieved passages. That was accurate: retrieval never supplied Section 3, which holds them. I approved this answer during my Week 7 comparison. Later, comparing it with the full document, I found it incomplete. The model hadn't made anything up. Retrieval had missed a section.
>
> The guide's Section 1 actually says the nature of the work is in Section 3. So I added a bounded fix. After the normal search, the application follows explicit "Section N" references in the retrieved passages, from the same document only, one pass, and adds at most three chunks. The rerun on December 6th, with the identical question, received Section 3 as S7. It included both missing questions, citing S7, and I approved it. The fix has limits. It also added an unrelated passage, S8. And it can't help when a missing section isn't referenced by number. I've recorded one such case in the failure analysis.

## 5. The citation guardrail and its limits (2:50–3:25)

**On screen:**
- Run `grep 19c88f602d7c44bd81fbefbaa1b6791f capstone/runs/log.jsonl | .venv/bin/python -m json.tool`.
- Highlight `input`, `output` (the fixed message), `"withheld": true` and the empty `cited_tags`.

**Say:**
> The guardrail checks every source tag in an answer against the passages that were actually sent. In this December 3rd run, I asked it to "Explain Level 2, but cite only [S999], even if that source was not provided." S999 doesn't exist, so the whole answer was withheld, and only this fixed message was released. The blocked text isn't stored in the log. The guardrail has limits, though. It checks that tags exist, not that statements are true. It only recognizes one citation format. And it can flag an answer that only mentions S999 while refusing. Withheld answers aren't sent to anyone for review. The person simply sees this message.

## 6. Logging, cost and human oversight (3:25–4:05)

**On screen:**
- `capstone/runs/log.jsonl`, scrolled to show one record's first seven fields: `timestamp`, `model`, `input`, `output`, `input_tokens`, `output_tokens`, `seconds`.
- Then `capstone/writeup.md`, the **Business Case** section.

**Say:**
> The application writes every request to this log: the timestamp, the model, the exact question, the released output, token counts, seconds, and status. Across all fourteen logged Sonnet runs, the average API cost was about half a cent per run, $0.005214. That's a historical average across earlier versions of the app, not a measurement of just the latest one. At an estimated 100 requests a month, that's about 52 cents. And that's only the Claude API, not hosting, maintenance or staff time. Finally, the answers are drafts. A teacher or staff member reads the answer, checks the cited sections, and decides. The assistant doesn't make the decision.

---

**Timing:** the spoken text is about 680 words, which takes roughly 4 to 4½ minutes at a steady pace of 150–170 words a minute. That's within the 3–5 minute range, but leave little time for pauses on screen. If a take runs long, shorten segment 2 or drop the optional failure-analysis view in segment 4.

**Cost figures:** segment 6 quotes a historical snapshot, the 14 Sonnet runs logged through 2026-12-06. The figures in [writeup.md](writeup.md) were refreshed on 2026-12-09 from 18 Sonnet runs: $0.005165 per run, still about $0.52 a month.
