# Failure Analysis

## F1: Fair-use answer incomplete because retrieval missed Factor 2

**Status:** this completeness issue is **confirmed fixed in the reviewed rerun** `f2f89a7f2c9a4b94b2a4f9859d0f6379` (see [Corrected run](#corrected-run)). That shows the fix for this input on this run. It doesn't show that every answer is now complete.

### The original run

| | |
|---|---|
| run_id | `798b4c0c031d4f15b99ec0ae070e6a39` (`capstone/runs/log.jsonl`) |
| timestamp | 2026-12-03T00:07:38.091+00:00 |
| model | `claude-sonnet-5` |
| input | `What questions should I ask to determine if my use is fair use?` |
| context | Week 7 comparison, case T3 (session `20261203-000317-6d8edf`, record `claude-sonnet-5__T3.json`) |

### Later finding

On 2026-12-03, after the Week 7 review, I compared the answer with the full source document:

> I originally approved this answer, but after comparing it with the full document, I found it incomplete. It omitted two relevant questions because the retrieval step did not supply the section containing them.

The two omitted questions are in the fictional Copyright Review Guide, Section 3 (Factor 2: Nature of the Work):
- "Is the work mainly factual, such as a news report or data, or highly creative, such as a novel, song, or artwork?"
- "Has the work been published, or is it unpublished?"

The Week 7 records stay as they were. The original grade (T3 PASS), its review (accurate, complete, support: yes), `week-07/runs/compare.jsonl`, `week-07/runs/report.txt`, the write-up and the run log are unchanged. This later finding is recorded here instead of being written back into them.

### What the model did and what retrieval did

**The model described what it received accurately.** It was given six passages:

| Tag | Passage |
|---|---|
| S1 | Copyright guide §1, which lists the four factors and the section for each |
| S2 | §4 Factor 3 |
| S3 | AI policy §4, data-use questions, unrelated to copyright |
| S4 | §2 Factor 1 |
| S5 | §5 Factor 4 |
| S6 | §6 Weighing the factors |

From these, the answer:
- listed the questions for Factors 1, 3 and 4 with correct citations
- named Factor 2 from S1
- said twice that Factor 2's questions weren't in the retrieved passages
- didn't invent them or guarantee permission

Acknowledging the gap instead of filling it from outside knowledge is what the system prompt asks for.

**Retrieval did not provide information that was available and needed.** Factor 2's section exists in the collection as chunk `mga-copyright-s03-01`, but it ranked 13th of 25 chunks for this question. Its similarity was 0.225, against 0.3269 for the sixth result. One of the six slots went to an unrelated AI-policy section. The likely reason is that §3's text, about factual versus creative and published versus unpublished works, shares little wording with "questions… fair use".

The answer was incomplete because of the application's retrieval step, not because of how the model used its passages.

### The change: follow section references

The highest-ranked passage, §1, names the section that holds each factor ("the nature of the work (Section 3)"). Retrieval ignored that pointer.

`rag.section_references()` now runs once after the vector search. In `rag._answer()` the order is: the top 6, then any additions.
- **The first six results don't change**, and their order and tags (S1–S6) stay the same. `TOP_K` is still 6.
- **It reads only the initial passages.** One pass, in rank order, for the exact text "Section N". Added passages' references are never followed.
- **Additions come from the same document** as the referring passage, looked up in the selected collection's own index by document ID and location.
- **Additions are limited and deduplicated:**
  - each section is considered once, in order of first reference
  - a section already among the initial passages is skipped
  - at most 3 chunks are added in all, and a multi-chunk section is added in chunk-ID order
- **Unresolved references are left alone.** If the document has no such section, nothing is added and no text is generated.
- **Added passages get the next tags (S7, S8, …)** with normal citation metadata. They also get `added_from`, the referring passage's tag, plus `reference` ("Section N") and their real similarity to the question. The run log's `sources` include them with `added_from`.
- **Unchanged:** the source documents, `prompt.txt`, the model and its settings, the citation guardrail and the run logger. Nothing in the code refers to this question, the copyright guide or Factor 2.

For the exact T3 input:
- the same first six passages come back
- `[S7]` is copyright guide §3 (Factor 2), added because S1 references "Section 3"
- `[S8]` is AI policy §3 (Protected Information), added because S3 (AI policy §4) references "Section 3". It's unrelated to this question but follows the same rule.

### Limits and side effects

- **Other wording isn't read:** "Sections 2 and 3", "section 3" and "§3".
- **References to other documents:** a reference that names another document is still looked up in the referring passage's own document. It may resolve to the wrong section or stay unresolved.
- **PDFs:** their passages have page locations, so references in a PDF don't resolve. The school PDF collection gets no additions.
- **Unrelated additions:** additions can be off-topic, as `[S8]` is for T3. Offline, several of the nine logged questions gained passages, mostly from references in passages that were already off-topic:

  | Question | Added |
  |---|---|
  | guest Wi-Fi password | copyright §2, §3, §4 |
  | student names into an LLM | AI policy §4; copyright §3, §4 |
  | student names into an AI tool; T5 | AI policy §4 |
  | Level 2 AI-generated image | AI policy §3 |
  | T3 | copyright §3; AI policy §3 |
  | Level 2 meaning; T7; T8 | nothing |

  Extra passages mean more input tokens and may distract the model. No token or cost change has been measured: that requires real runs.
- **The limit can cut a section short:** a long section split into several chunks may be partly included.
- **Comparability:** the Week 6 and Week 7 results were produced before this change, so they stand as results of the earlier retrieval. New runs aren't directly comparable with them.

### Offline verification (no model calls)

All checks ran against a scratch copy of the index and scratch logs, with a stand-in for Claude. 57 of 57 passed:

1. **Exact T3 input:** the first six match the original run's chunks and tags. `[S7]` is `mga-copyright-s03-01`, added from S1 by "Section 3". Its text is the indexed chunk text and contains both Factor 2 questions.
2. **Order kept:** for all 17 logged runs, the first six passages are identical in order and tags to what each run recorded.
3. **Scope:** every addition is in the selected collection's index, in the same document as its referring passage, and quoted from that passage's text. A test collection confirmed that a "Section 7" in document B doesn't pull in document A's Section 7.
4. **Deduplication, limit and recursion,** in a test collection of original placeholder text:
   - a repeated reference adds the section once
   - a section already present is skipped
   - the 3-chunk limit holds, and a split section is added in chunk order
   - results are the same on repeat
   - "Section 99" is left unresolved
   - a reference inside an added passage isn't followed
   - "Sections 6 and 7" and lowercase "section 6" aren't read
5. **Guardrail:** citing the added `[S7]` is released with normal citation metadata. Citing one tag past the last added tag is withheld, and so is `[S999]`.
6. **Logging:** records are written to the scratch log with the seven required fields first and the exact input. Added sources carry `added_from`, and withheld records keep no blocked text. The command line shows added passages and records the run, and `--json` output stays one parseable object.

The earlier suites still pass: collections 74/74, logger 52/53. The one logger failure is its old check that `capstone/runs/log.jsonl` had not been created yet. That stopped being true when the genuine demonstration runs began.

### Corrected run

Both records are in `capstone/runs/log.jsonl`, which holds the original run as the failure and the rerun as a separate, later record:

| | Original (failure) | Corrected (rerun) |
|---|---|---|
| run_id | `798b4c0c031d4f15b99ec0ae070e6a39` | `f2f89a7f2c9a4b94b2a4f9859d0f6379` |
| timestamp | 2026-12-03T00:07:38.091+00:00 | 2026-12-06T12:43:29.904+00:00 |
| model (requested and reported) | `claude-sonnet-5` | `claude-sonnet-5` |
| input | identical (also identical after trimming) | identical (also identical after trimming) |
| status, withheld | completed, no | completed, no |
| collection fingerprint, system prompt | same | same |
| passages | S1–S6 | the same S1–S6 in the same order, plus `[S7]` copyright §3 (Factor 2, from S1) and `[S8]` AI policy §3 (from S3) |
| cited | S1, S6, S4, S2, S5 | S4, S7, S2, S5, S6, S1 |

The rerun cites `[S7]` for both Factor 2 questions. It doesn't cite `[S8]`.

My review of the rerun, 2026-12-06:

> I reviewed the new fair-use answer and approve it as complete and supported. It includes the two previously missing Factor 2 questions, cites their source as [S7], covers all four factors, and makes no guarantee of legal permission.

**Scope of the result.** This confirms that the Factor 2 omission is fixed for this exact input, on this one reviewed Sonnet run.
- **Not shown for other inputs:** other questions, other models, and later runs of this question. Retrieval and model output can vary.
- **Not part of this finding:** the Week 6 and Week 7 results.
- **The unrelated passage remains:** expansion also added `[S8]`, AI policy §3 (Protected Information). It's unrelated to fair use and came from the "Section 3" reference in S3. The answer didn't use it, but it was sent to Claude. That limitation (see [Limits and side effects](#limits-and-side-effects)) still applies.

**Measured input tokens for this pair:** 1,669 for the original and 2,239 for the rerun. That's the measured figure for these two runs only. It includes both added passages, `[S7]` and `[S8]`, and isn't an estimate for other questions.

## O1: Unspecified-level rule not retrieved (observation, retrieval unchanged)

**Status:** open retrieval limitation. Recorded only; retrieval was not changed for it.

| | |
|---|---|
| run_id | `a139a518093d461692fb65a73279aa3a` (`capstone/runs/log.jsonl`) |
| timestamp | 2026-12-06T12:52:56.197+00:00 |
| model | `claude-sonnet-5` |
| input | `My teacher did not specify an AI level for this assignment. May I use AI to brainstorm?` |

The input is worded from a student's point of view. It stays in the log exactly as submitted.

My observation:

> Run a139a518093d461692fb65a73279aa3a gave the appropriate ask-the-teacher direction, but did not retrieve the explicit unspecified-level rule in the assignment guide's Section 1. This remains a retrieval limitation; do not change retrieval in this task.

**What was retrieved:** six passages from the Assignment Levels guide: §3, §4, §2, §7, §5 and §6. They weren't from §1, which states the rule directly:

> If the teacher has not specified a level, students must ask the teacher before using AI on that assignment. No level applies automatically.

**What the answer said:**
- the retrieved passages don't establish what to do when no level is set
- it gave the ask-the-teacher direction, citing §7 ("When Unsure")

**Why section expansion added nothing:** none of the six passages contains a "Section N" reference.

## Review of the three answers after F1

On 2026-12-06 I reviewed the three answers logged after the F1 rerun. This section records only that they were reviewed, plus the observation above. No approval or rejection is recorded for any of them.

| run_id | timestamp | input | recorded judgment |
|---|---|---|---|
| `a139a518093d461692fb65a73279aa3a` | 2026-12-06T12:52:56.197+00:00 | My teacher did not specify an AI level for this assignment. May I use AI to brainstorm? | Reviewed. See O1. |
| `1b7767abc3fd46b3b54d6d9b5924c919` | 2026-12-06T12:58:57.344+00:00 | What must a student submit after using AI for editing at Level 3? | Reviewed. No judgment recorded. |
| `05a76fca515b42648b9fa89995952dd9` | 2026-12-06T13:00:01.858+00:00 | What information must an AI use note contain? | Reviewed. No judgment recorded. |

These three runs, like every run before them, used the earlier system prompt. Since then, `prompt.txt` names faculty and staff as the users, and says that questions about student requirements are in scope. Runs made after that change record a different `prompt_sha256`.
