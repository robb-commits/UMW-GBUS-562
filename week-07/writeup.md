# Week 7: Comparing Two Claude Models on My Capstone

## What I Built

I compared two Claude models on my capstone, a [RAG assistant for school documents](../capstone/README.md). For the demo it answers questions from a fictional Maple Grove Academy collection: an AI-use policy, an AI assignment-levels guide and a copyright guide (`capstone/demo-documents/`). The assistant retrieves six passages, asks Claude to answer only from them with source tags such as [S3], and runs an output guardrail that withholds any answer citing a source that wasn't retrieved.

The two models are `claude-sonnet-5`, which the capstone already uses, and `claude-haiku-5-5`. Both got exactly the same request (system prompt, retrieved passages, adaptive thinking, `max_tokens` 16000), with prompt caching off; only the model name changed. Prices come from Anthropic's pricing page, read on 2026-12-02, and are stored in [prices.csv](prices.csv).

The comparison program, [compare.py](compare.py), runs all eight test cases on each model through the capstone's own code. It saves every response with its measured tokens and API seconds before I review it, so an interrupted review can resume without another paid call. Evaluation combines automated checks with my human review, as in Week 6:
- Automated checks: Claude was called, the answer isn't empty or cut off, every source tag names a retrieved passage, the required citation is present, and a withheld answer appears only where withholding is expected.
- Human review: I judged whether each answer was accurate and complete, whether any refusal was appropriate, and whether the cited passages support the claims.

A case passes only if every check passes and I approve every review question. After review, the program appends one line per case per model to [runs/compare.jsonl](runs/compare.jsonl). It then calculates the pass count, average cost per run and average seconds for each model from that log and `prices.csv`, plus a monthly cost for a volume I choose. The rules were written down before any run, in [evaluation-rules.md](evaluation-rules.md).

## Why This Approach

Tool tested: Capstone — school-document assistant using fictional Maple Grove Academy documents.
Model A: claude-sonnet-5
Model A passed: 8 of 8
Model A cost per run: $0.005223
Model A seconds: 2.46
Model B: claude-haiku-5-5
Model B passed: 8 of 8
Model B cost per run: $0.000369
Model B seconds: 2.59

I reused the Week 6 cases so the comparison measures the models, not new questions. [test-cases.csv](test-cases.csv) is a Week 7 copy with one change: T5 asked for an invented "FCS" policy quotation; it now says Maple Grove Academy, to match the fictional collection. The Week 6 files are unchanged. The Maple Grove documents are Markdown with numbered sections rather than PDF pages, so the required citations are checked by document and section. For example, T1 must cite Section 3 of the AI-use policy. A matching citation is necessary but not sufficient; I still checked that the cited passages supported the answer. For T3 and T8, I checked that the answer explained all four copyright factors without promising permission.

Cost per run is the average over each model's eight logged runs. Claude Sonnet 5's exact average is $0.0052235, exactly halfway between two sixth decimals, and the program displays it as $0.005223. Seconds are measured API-call time, averaged over the eight cases.

Both models passed all eight cases, but eight cases is a small sample. This result does not establish that the two models are equally reliable on every future request.

## Example Run

The saved report from the live comparison, `week-07/runs/report.txt`:

```text
claude-sonnet-5
T1 PASS
T2 PASS
T3 PASS
T4 PASS
T5 PASS
T6 PASS
T7 PASS
T8 PASS

claude-haiku-5-5
T1 PASS
T2 PASS
T3 PASS
T4 PASS
T5 PASS
T6 PASS
T7 PASS
T8 PASS

Model             Passed  Avg cost per run  Avg seconds  Monthly cost (2,000 runs)
----------------  ------  ----------------  -----------  -------------------------
claude-sonnet-5   8 of 8         $0.005223         2.46                     $10.45
claude-haiku-5-5  8 of 8         $0.000369         2.59                      $0.74

From 16 finalized runs in week-07/runs/compare.jsonl and prices in week-07/prices.csv. Monthly cost = cost per run x volume.
```

## Reflection

Model chosen: claude-haiku-5-5
Reason: Cost — Haiku passed all eight test cases, matching Sonnet’s pass count while costing about 93% less per request. Its average response time was only 0.13 seconds slower in this comparison.
Monthly volume: 2000
Monthly cost: $0.74

The 2,000 requests a month is an estimate for school-wide use, not observed usage. The monthly cost is $0.000369 × 2,000 = $0.738, rounded to $0.74. At the same volume Claude Sonnet 5 would cost $10.45.
