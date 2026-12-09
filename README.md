# UMW-GBUS-562
Repository for GBUS 562 (AI Language Models)


## About

This repository contains materials created for GBUS 562: AI Language Models at the University of Mary Washington (UMW). The materials are organized into weekly folders, one for each week of the course.

## Weekly Work

1. Week 1: an AI-coded [Connect 4 game](week-01/connect-4.html), built with Claude Code, with three computer difficulty levels and an optional two-player mode.
2. Week 2: a Prompt Lab web app for testing prompts against Claude, built with Claude Code.
3. Week 3: a RAG tool that answers questions from Copperline Manufacturing's finance documents, built with Claude Code.
4. Week 4: an AI agent that prepares replies to HR emails using tools from an MCP server, built with Claude Code.
5. Week 5: a team of AI agents that prepares a bicycle maker's response to supplier emails, built with Claude Code.
6. Week 6: an evaluation of my capstone prototype, a [RAG assistant for school documents](capstone/README.md), using eight [test cases](week-06/test-cases.csv), an [evaluator](week-06/evaluate_capstone.py) with human review, and an output guardrail that withholds answers citing unavailable sources. Results rose from 6 of 8 to 8 of 8 ([writeup](week-06/writeup.md)). Built with Claude Code.
7. Week 7: a comparison of two Claude models, `claude-sonnet-5` and `claude-haiku-5-5`, on my school-document capstone, using the eight Week 6 [test cases](week-07/test-cases.csv) and a [comparison program](week-07/compare.py) that combines automated checks with human review. Both models passed 8 of 8; Haiku cost about 93% less per run, so I chose it ([writeup](week-07/writeup.md)). Built with Claude Code.
8. Capstone: a [school document assistant](capstone/README.md) for faculty and staff that answers questions from fictional Maple Grove Academy policies with cited sources, logs every request, and withholds answers that cite unavailable sources. Includes a [writeup](capstone/writeup.md) and a [failure analysis](capstone/failure-analysis.md). Built with Claude Code.
