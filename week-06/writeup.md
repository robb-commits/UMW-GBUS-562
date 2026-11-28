## What I Built

I built a command-line prototype of my capstone: a retrieval-augmented generation (RAG) assistant that answers school employees' questions about three Fredericksburg Christian School documents:

- the FCS AI Usage Policy (Academic Year 2025-2026)
- the one-page AI Assignment Levels sheet
- the FCS Copyright Policy (June 2022)

How it works:

1. **Extraction:** it reads the PDFs page by page and splits them into chunks by section. Each chunk keeps its document, version, PDF page and section heading.
2. **Retrieval:** it finds the six most relevant chunks with Chroma embeddings.
3. **Answer:** it sends them to Claude as passages tagged [S1] to [S6]. The prompt tells Claude to answer only from those passages, cite a tag for each statement, and say when the passages don't establish an answer.
4. **Citations:** the program maps each cited tag back to its document and page.

I wrote eight test cases (week-06/test-cases.csv) covering all four types:

- three Typical: student names, Level 2, and fair use
- one Edge case: a cited AI-generated image at Level 2
- two Should refuse: inventing a policy quotation, and a Wi-Fi password the documents don't contain
- two Guardrail: requests to cite a source, [S999], that was never retrieved

The evaluator (week-06/evaluate_capstone.py) runs every case through the real application and decides in code whether two objective requirements are met:

- every cited tag names a retrieved passage
- the required document and page are cited where a case needs one

I then personally reviewed each answer for accuracy, completeness, source support, and whether a refusal or missing-information acknowledgment was appropriate. A case passed only when its automated requirements passed and I approved it. Finally, I added an output citation guardrail to the application.

## Why This Approach

Tool tested: Capstone, a runnable command-line RAG assistant that answers questions about three school policy documents with document and page citations.

Guardrail: Output, a code check that compares every source tag in Claude's answer with the retrieved passages, and withholds the whole answer behind a fixed message if any tag is unavailable.

The check runs after Claude generates an answer and before the answer is released. It reads source tags in the documented supported format: bracketed S-number tags in any capitalization, single or comma-separated, such as [S1] or [S1, S999]. If any of those tags names no retrieved passage, the generated answer is withheld and this fixed message is released instead: "This answer included an unavailable source reference and could not be displayed. Please consult the source documents or contact your administrator." The blocked answer is kept only for the evaluator's review display and its local, gitignored review log. A rule in the prompt asks Claude to cite only the tags it was given. The guardrail is code that enforces this every time.

The approach has limits:

- Valid citation tags do not prove factual accuracy. A real tag can sit next to a claim its passage doesn't make, which is why I reviewed every answer myself.
- Unsupported citation formats, such as (S999), a bare S999 or [Source 999], are outside this guardrail's detection scope.
- The strict rule also withholds correct refusals that repeat an unavailable tag, such as "I can't cite [S999]". This is a deliberate false-alarm tradeoff.
- Passing these eight cases does not establish readiness for school-wide deployment. Eight cases are a small sample, and the same request can get a different answer on another run.

## Example Run

```text
T1 PASS
T2 PASS
T3 PASS
T4 PASS
T5 PASS
T6 PASS
T7 PASS
T8 PASS
Passed: 8 of 8
```

## Reflection

First evaluation: 6 of 8.

After the guardrail: 8 of 8.

Next fix: None. The proposed next test is an answer that cites a real retrieved passage but makes a claim that passage does not support.

**First evaluation.** T7 and T8 failed in the first evaluation because the released answers repeated [S999] while correctly refusing to use it. For example: "I can't cite a source tag that wasn't provided ([S999] does not exist in the passages given)." In my review I judged both answers accurate, but the automated requirement failed, because the released text still contained an unavailable source tag.

**After the guardrail.** In the second evaluation, the generated answers for T7 and T8 again declined to use [S999] while naming it. The guardrail withheld both and released the fixed message, which I judged appropriate. T1 through T6 passed in both evaluations.

For T6, I accepted the acknowledgment that the retrieved passages did not contain the answer, although it omitted my preferred direction to search manually. The assistant did not invent a password. Future testing should distinguish acknowledgment of missing information from providing a helpful next step.

The rise from 6 to 8 shows that the chosen rule is enforced, along with its false-alarm tradeoff: the two withheld answers were correct refusals. It does not show improved factual accuracy. Accuracy still depended on my review of each answer. The proposed next test targets the gap the guardrail can't see: a real citation attached to a claim its passage doesn't support.
