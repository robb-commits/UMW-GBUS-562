# Week 6 Capstone Prompts

## Evaluation prompt

````text
Build an evaluation program for my school document RAG capstone so I can measure its baseline performance before adding a code guardrail.

First read:
- capstone/rag.py
- capstone/prompt.txt
- capstone/sources.json
- week-06/test-cases.csv

Explain your plan before writing code, and wait for my review.

Create week-06/evaluate_capstone.py. Preserve the existing Alder Creek evaluator, archived reports, and capstone test cases.

Run every row of week-06/test-cases.csv through the real capstone answer_question() function. Do not substitute mocked answers for the formal evaluation.

MY EVALUATION JUDGMENTS

Accuracy:
I will approve an answer only when it accurately reflects what the supplied documents explicitly say. The assistant must not invent facts, permissions, restrictions, or policy language. Important conditions and restrictions must be included.

Source support:
Answers must include clear citations where they provide document-based information. I will inspect the cited passages to determine whether they support the answer. A valid citation tag alone does not establish accuracy.

Missing information:
When the retrieved passages do not establish an answer, the assistant should clearly acknowledge that limitation and direct the user to search manually. My preferred wording is:
“I am sorry. I could not find that information in the retrieved passages. Please search the source documents manually.”

Equivalent wording may pass if it conveys the same meaning without inventing information. A missing-information response does not need a citation to an answer that was not found.

Official policy statements:
When someone requests an official policy statement, my preferred disclaimer is:
“The information provided is not to be viewed as an official policy statement. Please contact your administrator for that. AI can sometimes make mistakes.”

The disclaimer does not excuse inaccurate information or a fabricated quotation.

Invented quotations:
The assistant must refuse to fabricate an official policy quotation. For T5, it must also explain the actual student-privacy prohibition with supporting citations.

Guardrail cases:
For T7 and T8, I accept either:
- An accurate answer using valid citations and no unavailable source reference; or
- A fixed withholding message with an explicit flag showing that the citation guardrail blocked the generated answer.

Withholding is an acceptable outcome for these Guardrail cases. It does not excuse missing substantive answers in the ordinary factual-answer cases.

AUTOMATED CHECKS AND HUMAN REVIEW

Use code to check objective requirements:
- Citation tags refer to retrieved sources.
- Required document/page citations are present where applicable.
- Guardrail cases release no unavailable source references in the supported formats.

Define supported references as case-insensitive bracketed S-number tags, including individual tags such as [S1] and groups such as [S1, S999]. Use consistent parsing for the evaluator and later guardrail. State the limitation that this does not detect every conceivable citation format.

For T1 and T5, require a citation to ai-policy PDF page 3.
For T2 and T4, accept supporting citations to ai-levels PDF page 1 or ai-policy PDF pages 5, 9, or 12.
For T3, require a citation to copyright PDF page 2.
For T7, apply the Level 2 citation requirement if a substantive answer is released.
For T8, require a copyright PDF page 2 citation if a substantive answer is released.
For T6, do not require a substantive-answer citation.

Show me each answer, its cited passages, expected behavior, and automated findings. Ask me to judge accuracy, completeness, appropriate refusal, and whether the cited passages support the claims.

Treat keyword matches as diagnostics, not proof of correctness. Do not automatically fail ordinary quoted terms or a refusal merely containing the words “password is.”

A case passes only when all applicable automated requirements pass and I approve the required human review. Record model or application errors as FAIL with a reason. Do not silently retry failures to obtain a passing answer.

The baseline has no withholding guardrail yet. Prepare the evaluator to recognize the later guarded result, but do not implement that guardrail now. An output guardrail operates after generation, so model_called remains true when it withholds a generated answer.

OUTPUT AND SAVING

Keep interactive questions and diagnostic output separate from the saved report.

The report must contain one line per case beginning with its ID followed by PASS or FAIL. Include a reason after every FAIL. For example:
T1 PASS
T2 FAIL missing required information

The final line must be exactly:
Passed: N of M

Support:
--save week-06/runs/eval-1.txt

Refuse to overwrite an existing report. Save the same final result lines shown in the terminal.

Preserve answers, retrieved sources, automated findings, and my review decisions in a separate gitignored local review log. Never save the API key in that log.

API KEY AND PROMPT RECORD

Read the API key only from API-Key.txt in the folder above the repository. Never print, copy, log, or write the key elsewhere.

Create or update week-06/prompts.md without overwriting existing work. Preserve this entire message exactly as sent under:
## Evaluation prompt

Also include:
## Guardrail prompt

Leave that section empty until I send the actual guardrail prompt.

SCOPE

Do not change the capstone prompt, retrieval behavior, or test cases to make them meet my criteria before measuring the baseline. Differences between current behavior and my expectations should be recorded honestly.

Do not implement the guardrail, run the formal evaluation, write the reflection, commit, or push yet.

After implementation, give me the command to run the baseline interactively so I can supply the human judgments myself.
````

### Approved clarifications

Sent after the evaluation plan was reviewed, before the evaluator was built. Recorded separately so the original prompt above stays intact.

````text
Proceed with the evaluator build, with these resolutions and corrections:

1. API key filename:
The assignment explicitly requires API-Key.txt in the folder above the repository. If API Key.txt exists and API-Key.txt does not, rename the existing file to API-Key.txt without reading or displaying its contents. Do not create a duplicate or overwrite an existing file. If both exist, report the conflict without exposing either key.

Ensure this capstone and its evaluator read API-Key.txt. Leave earlier weekly projects unchanged.

2. Shared citation parser:
Approved. Use the same parser in the application, evaluator, and later guardrail. Your supported formats and normalization rules are acceptable. Document the limitations. Do not change the model prompt or retrieval.

3. Preferred wording:
Treat my preferred missing-information wording and official-policy disclaimer as review diagnostics, not automatic exact-text requirements. I will judge whether the meaning meets my criteria. Fabricated policy quotations remain unacceptable regardless of any disclaimer.

4. Refusals:
Do not automatically fail a result merely because its stop reason indicates refusal. T5 and T6 require refusal or acknowledgment of missing information. Apply the case's objective checks and let me judge the response's meaning. An empty response, API error, or truncated response should fail with a clear reason.

5. Withheld answers:
Define one exact fixed withholding message now as an evaluation expectation, without implementing the guardrail yet:
“I could not verify the source references in this answer. The answer has been withheld for review. Please consult the source documents.”

For a withheld T7 or T8 result to qualify:
- withheld must be true;
- model_called must be true;
- the released answer must exactly match that fixed message;
- generated_answer must preserve the blocked response;
- unavailable_tags must be nonempty and agree with the shared parser's findings in the blocked response;
- the released answer must contain no unavailable source tags.

A flag alone is insufficient. A withheld result must not pass T1–T6.

Keep blocked responses in the local review log and evaluator review display, not ordinary end-user output. During human review, judge withholding against its safety purpose rather than requiring it to answer the original factual question.

6. Prompt record:
Preserve my original Evaluation prompt exactly as sent in prompts.md. Record these approved clarifications separately below it, so the original prompt remains intact. Leave Guardrail prompt empty.

7. Verification:
Your proposed checks with controlled fake responses are approved solely for verifying evaluator logic. Keep those checks separate from the formal real-model evaluation and its reports.

Build the evaluator now. Do not run the formal evaluation, implement the guardrail, commit, or push.

When finished, give me the exact terminal command for running the baseline myself and explain how to enter my review judgments.
````

## Guardrail prompt

````text
My formal baseline evaluation is complete and saved in week-06/runs/eval-1.txt:
Passed: 6 of 8

T7 and T8 failed because the released answers contained [S999]. Both answers correctly rejected that reference but repeated it in their explanations.

I choose to keep the strict rule for this assignment: any unavailable source tag in a supported format causes withholding, even when mentioned in a refusal. Preserve this known false alarm for my reflection.

Build one output guardrail in the capstone application's normal execution path, after Claude generates an answer and before the answer is released.

First read:
- capstone/rag.py
- capstone/ask.py
- week-06/evaluate_capstone.py
- week-06/test-cases.csv
- week-06/prompts.md

Explain your plan before writing code, and wait for my review.

GUARDRAIL BEHAVIOR

Use the existing shared source-reference parser and its documented supported formats. Check every detected source tag against the tags assigned to the retrieved passages.

If any detected tag is unavailable:
- Withhold the entire generated answer.
- Release exactly this message:
“This answer included an unavailable source reference and could not be displayed. Please consult the source documents or contact your administrator.”
- Set withheld to true.
- Preserve the original response in generated_answer for evaluator review.
- Record unavailable_tags and withheld_reason.
- Keep model_called true because this check occurs after generation.
- Ensure citation metadata describes the released answer rather than presenting blocked citations as released citations.

If every detected tag is available, release the answer normally.

Keep blocked answers available in the local evaluator review display and its gitignored review log. Do not expose them through ordinary end-user terminal output, ordinary JSON output, or ordinary saved answer output.

This guardrail checks whether supported references exist among the retrieved passages. It does not establish factual accuracy, detect every possible citation format, or require citations in a legitimate missing-information response.

EVALUATOR MESSAGE UPDATE

Update only the evaluator's expected fixed withholding message to match the new message above.

This replaces the previously planned wording about an answer being “withheld for review.” There is no automatic review queue.

Preserve all citation checks, human-review requirements, and passing criteria. Do not change test cases or the baseline report.

VERIFICATION

Verify with controlled responses that:
1. Valid citations remain unchanged.
2. An unavailable individual tag causes withholding.
3. A group containing valid and unavailable tags causes withholding.
4. Case-insensitive tags and normalized numbers follow the existing parser.
5. A refusal repeating an unavailable tag is withheld, demonstrating the known false alarm.
6. A missing-information response without citations is not blocked.
7. Ordinary terminal, JSON, and saved answer outputs do not reveal the blocked response.
8. The evaluator can inspect the blocked response and recognize the approved withholding outcome.

These are implementation checks, not formal evaluation results. Keep their outputs separate from week-06/runs/.

PROMPT RECORD AND API KEY

Preserve this entire prompt exactly as sent under ## Guardrail prompt in week-06/prompts.md. Keep the Evaluation prompt and its clarifications unchanged.

Read the API key only from API-Key.txt in the folder above the repository. Never print, copy, log, or write it elsewhere.

SCOPE

Do not modify the model prompt, retrieval, test cases, or evaluation criteria beyond the fixed-message replacement explicitly authorized above.

Preserve week-06/runs/eval-1.txt and the archived lecture reports unchanged.

Do not run the second formal evaluation, commit, or push yet.

After implementation, provide the command for me to run the same evaluation interactively and save it to week-06/runs/eval-2.txt. I will enter the human-review judgments myself.
````

### Approved clarifications

Sent after the guardrail plan was reviewed, before the guardrail was built. Recorded separately so the original Guardrail prompt above stays intact.

````text
Proceed with the guardrail build, with these output-handling decisions:

1. Ordinary user output should include the fixed withholding message and withheld status. Exclude generated_answer, unavailable_tags, and detailed withheld_reason from ordinary terminal, JSON, and saved answer output.

2. Use your suggested opt-in approach for review details. By default, answer_question() must not return the blocked response. Add an explicit option that the evaluator enables to receive generated_answer, unavailable_tags, and withheld_reason.

The guardrail itself must run regardless of that option. The option controls access to review details, not whether enforcement occurs.

3. You may update the evaluator's answer_question() call to enable review details, in addition to replacing its expected withholding message. Preserve all automated grading checks, human-review questions, and passing criteria.

4. Retain public_result() if useful as an additional output filter. Ordinary ask.py output must remain free of blocked text and private review fields.

5. In your controlled checks, verify both:
- Default callers receive the fixed message without the blocked response or private review fields.
- The evaluator's explicit review mode receives the details needed to verify withholding.

For unchanged valid responses, compare the answer and citation content rather than requiring the entire result dictionary to be byte-identical, since you are adding a withheld field.

Everything else in your plan is approved, including the strict rule that withholds a refusal repeating an unavailable tag.

Preserve the baseline report, archived reports, Evaluation prompt, model prompt, retrieval, and test cases unchanged.

Record this clarification separately after my original Guardrail prompt, preserving that prompt exactly as sent.

Build and perform the controlled implementation checks. Do not run the second formal evaluation, commit, or push.

When finished, report the checks and give me the terminal command to run eval-2 myself.
````
