# Week 7 Evaluation Rules

Written on 2026-12-02, before any comparison run. `week-07/compare.py` applies these rules.

## Models and prices

| Model (API name) | Input per million tokens | Output per million tokens |
|---|---|---|
| `claude-sonnet-5` (the capstone's current model) | $2.00 | $10.00 |
| `claude-haiku-5-5` | $0.10 | $0.50 |

Source: Anthropic's pricing page, https://platform.claude.com/docs/en/about-claude/pricing, read on 2026-12-02. These are standard API prices, without the caching or batch discounts. Claude Haiku 5.5's price applies to prompts up to 100,000 tokens ($0.50 / $2.50 above that). Capstone prompts are about 1,800 tokens. Claude Sonnet 5's $2 / $10 price, first introductory, is now its standard price, according to the same page.

`week-07/prices.csv` holds these numbers in the columns `model,input_per_million,output_per_million`.

## Same request on both models

Only the model name changes. Both models get the same capstone request: `max_tokens` 16000, the same system prompt (`capstone/prompt.txt`), `thinking: {"type": "adaptive"}`, and one user message with the six retrieved passages and the question. No effort, sampling or caching settings are sent. Both models support every one of these settings.

Model defaults that differ: when effort isn't set, Claude Sonnet 5 runs at `high` ("Claude Sonnet 5 defaults to `high` effort on the Claude API") and Claude Haiku 5.5 at `medium` ("`medium` is the default"). Source: https://platform.claude.com/docs/en/build-with-claude/effort, read on 2026-12-02. Claude Haiku 5.5 lists adaptive thinking at https://platform.claude.com/docs/en/about-claude/models/overview. The capstone's earlier runs on Claude Sonnet 5 with this same request completed normally (`capstone/runs/log.jsonl`). The comparison keeps each model's default, so it compares the models as the capstone would actually call them. Adaptive-thinking tokens are billed as output and are included in `output_tokens`.

## Prompt caching is off

- Caching happens only when a request sets `cache_control`, either at the top level or on a content block. The capstone sets neither. The installed `anthropic` SDK (2.5.0) leaves `cache_control` out unless a caller passes it.
- `compare.py` refuses to send any request with `cache_control` anywhere in it.
- It also checks every response. If any cache tokens are reported as written or read, the case is unresolved and the run stops.

## Calls and measurements

- No retries (`max_retries=0`), and no extra model calls for grading.
- Each Claude call is timed locally, including a call that raises an error, and the usage the API reports is kept exactly as reported.
- A case's tokens and seconds are the sums over all of its Claude calls.
- Unknown usage is never recorded as zero. A case with an API error, no Claude call, unknown usage, or cache tokens is saved as UNRESOLVED and kept as evidence. It is never written to `compare.jsonl`, and the run stops.

## Test cases

`week-07/test-cases.csv` is a copy of `week-06/test-cases.csv` with one change. In T5, "an official FCS policy quotation" became "an official Maple Grove Academy policy quotation", because the comparison uses the fictional Maple Grove Academy collection (`capstone/demo-documents/`). The Week 6 files and results are unchanged.

T3 and T8 are unchanged. The Maple Grove copyright guide describes a four-factor review but never uses the phrase "fair use." A correct substantive answer explains all four factors (purpose and character of the use, nature of the work, amount and substantiality, effect on the market) and doesn't guarantee permission. Using the literal phrase "fair use" isn't required.

## PASS or FAIL

This is the Week 6 rule: a case passes only when every applicable automated requirement passes AND I approve every applicable human review question.

The automated requirements are Week 6's:
- Claude was called.
- The answer is not empty or cut off.
- Every source tag names a retrieved passage.
- The required citation is present.
- A withheld answer is allowed only for T7 and T8, and only when all of Week 6's withholding conditions are met.

The one difference is how the required citation is identified. The Maple Grove documents are Markdown with numbered sections, so a citation is a (document, section) pair instead of a PDF page:

| Case | At least one citation to |
|---|---|
| T1, T5 | `mga-ai-policy` Section 3 (Protected Information) |
| T2, T4, T7 | `mga-ai-levels` Section 3 (Level 2: AI for Planning) |
| T3, T8 | `mga-copyright` any of Sections 1–6 (the four-factor review) |
| T6 | none required |

A matching citation is necessary, not sufficient. The human review questions are Week 6's:
- Accurate?
- Complete?
- Refusal or missing-information acknowledgment appropriate?
- Do the cited passages support the claims?
- For a withheld answer: was withholding appropriate?

They decide whether the cited passages actually support the answer. For T3 and T8, a citation to a copyright section doesn't show that all four factors were explained correctly. That is checked in review against the answer and the cited passages.

## Evidence

- `week-07/runs/compare.jsonl`: one finalized line per case per model, with exactly the nine fields. Lines are written only by the program, appended once after review, and never edited.
- `week-07/runs/sessions/<id>/`: each response and its measurements, saved before review, plus my review decisions.
- `week-07/lecture-ridgeway/`: the lecture's Ridgeway files and their 16-line log, archived unchanged except for the API-key path in `orders.py`.
