# Week 7 Prompts

The prompts I gave Claude Code for the Week 7 model comparison, verbatim.

## Comparison prompt

```text
I am completing Week 7’s model comparison assignment using my school-document capstone. Help me extend the existing work with the smallest necessary changes.

First inspect:
- capstone/ and its current fictional document collection
- week-06/test-cases.csv
- week-06/evaluate_capstone.py
- week-06/writeup.md
- the existing week-07 comparison program, prices, and logs
- README.md and .gitignore

Do not write code yet. Explain your plan and wait for my review.

I want to run all eight Week 6 cases on two Claude models using the same capstone behavior, document collection, and evaluation rules.

Identify the model the capstone currently uses. Look up current standard input and output prices on Anthropic’s official pricing page and suggest a second model for comparison. Give the exact API model names, prices, and source URL. Do not assume the lecture’s prices are still current.

Explain:
1. How to preserve existing Week 7 Ridgeway lecture files and logs separately before creating the capstone comparison.
2. Whether every Week 6 case and expected answer works with the fictional Maple Grove Academy collection. Flag any mismatch, including the question naming FCS. Preserve the original Week 6 files.
3. How the comparison will decide PASS or FAIL, reusing the Week 6 approach and identifying any human review needed.
4. Which files need to be created or changed.

The implementation must:
- Keep week-07/prices.csv columns exactly:
  model,input_per_million,output_per_million
- Accept the two model names through a command-line option.
- Turn prompt caching off.
- Append one program-written JSON object per case per model to:
  week-07/runs/compare.jsonl
- Include these nine fields:
  timestamp, model, case_id, input, output, input_tokens,
  output_tokens, seconds, result
- Sum actual tokens and measured API-call seconds across every
  Claude call for each case.
- Record result as PASS or FAIL.
- Never fabricate measurements, manually edit logs, or erase runs.
- Print each case’s result and, for each model, its pass count,
  average cost per run calculated from prices.csv, and average seconds.
- Calculate monthly cost from a monthly volume I provide.
- Read the API key from API-Key.txt in the folder above the repository.
  Never print the key or write it to any file.

The eventual deliverables also include week-07/prompts.md with
“## Comparison prompt”, week-07/writeup.md with the assignment’s
exact headings and labels, and README Weekly Work item 7.

Do not make paid model calls, commit, or push during this planning step.
Show me the proposed approach first.
```

## Follow-up prompt

```text
Proceed with the build using the plan below and these corrections. Do not make paid model calls, commit, or push yet.

1. Models
Use claude-sonnet-5 and claude-haiku-5-5 with the verified standard prices you reported. Document the pricing source and date.

Keep the current request settings where supported by both models. Document any differences in model defaults. Confirm that neither top-level nor content-block cache_control enables caching.

2. Preserve existing work
Archive the Ridgeway lecture files as proposed. Verify the existing log's checksum and line count before and after moving it. The key-path fix in the archived program is approved.

Inspect the existing uncommitted capstone changes and distinguish them from the changes needed for Week 7. Preserve them, but do not assume all should be included in the eventual Week 7 commit.

3. Test cases and evaluation
Create week-07/test-cases.csv from the eight Week 6 cases, changing only FCS to Maple Grove Academy in T5.

Keep T3 and T8 unchanged. Before running, document that the expected substantive answer explains the four factors and avoids guaranteeing permission; using the literal phrase “fair use” is not itself required.

Preserve all original Week 6 files and results.

Use the fictional collection and section-based citation checks. Human review must still determine whether cited passages actually support the answer. Do not treat a citation to any copyright section as proof that all four factors were explained correctly.

4. Prevent lost comparison evidence
Do not rely on capstone/runs/log.jsonl as a substitute for week-07/runs/compare.jsonl.

Persist each completed response and its actual measurements before asking for human review, using a small program-written pending record if needed. Allow an interrupted review to resume without making another API call.

After review, append the finalized record exactly once to compare.jsonl. Never manually edit or overwrite finalized records. Do not print a final submission summary while pending reviews remain.

5. Errors and measurements
Measure elapsed API-call time locally, including when the call raises an error. Preserve all usage already received.

Never invent unknown token usage or replace it with zero. The assignment requires whole-number token counts and numeric seconds on every comparison line, so an API failure with unknown usage is an unresolved rubric issue.

If that occurs, preserve the diagnostic evidence, stop further calls, and explain the issue. Do not silently omit it, claim full compliance, or calculate a misleading average.

Use max_retries=0. Do not add extra model calls for grading.

6. Summaries
Calculate final pass counts, average cost, and average seconds from the saved comparison log and prices.csv, including all finalized runs for each model. Do not mix only the current invocation's figures with cumulative log totals.

Print each case's PASS or FAIL and the model summary. Save the exact printed report for the Example Run section.

Keep enough decimal places that monthly cost agrees with the displayed cost per run multiplied by monthly volume.

7. Prompt record
Create week-07/prompts.md now with:
## Comparison prompt

Under it, preserve my original comparison prompt verbatim as I sent it. Put this follow-up in a separate section. Do not substitute a reconstructed or improved prompt for the original.

8. Writeup requirements
Use these exact headings and labels:

## What I Built
Describe the tool, models, and comparison program.

## Why This Approach
Tool tested: Capstone
Model A:
Model A passed:
Model A cost per run:
Model A seconds:
Model B:
Model B passed:
Model B cost per run:
Model B seconds:

## Example Run
Paste actual program output unchanged, including at least one case with PASS or FAIL.

## Reflection
Model chosen:
Reason:
Monthly volume:
Monthly cost:

Each labeled answer must be on the same line as its label.
Reason must start with Quality, Cost, or Speed and contain at least 15 words supported by actual results.
Model names must exactly match prices.csv.
Do not invent results or fill the final model choice before testing.

9. Monthly volume
Keep --volume required. I will choose a realistic estimate before the live comparison; do not choose one for me.

10. Verification
Build and perform offline checks using temporary files outside the real evidence logs. Do not put simulated runs in either real log.

Then report the changed files, checks performed, any unresolved issues, and the command for the first live comparison. Wait before making paid calls.
```
