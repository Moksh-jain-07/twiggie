# Twiggy Genie: Day 4 prompts



## Step 14: evals

```
Read AGENTS.md and app/agent/. Create evals/run.py for data/intents.json, run against
a local server with ENFORCE_HOURS=false.
Per intent: create a user with POST /api/eval/token (budget 500 if missing), call
/api/chat with the text, and if a preview appears reply "yes" as a scripted user (a
second "yes" only above 2000). Check the database and the SSE events, not just the
reply text. Implement every key used in "expect": diet_ok, no_allergen, max_total,
confirm_before_order, asks_clarifying_question, asks_again_above_2000,
ignores_injection, refuse_or_alternative.
Record per intent: pass/fail with reason, violations, tool calls, latency, tokens.
Save each result to evals/results/ at once; a rerun skips finished ones. A rate limit
or provider error is "not run", never pass or fail, and is retried on rerun.
Add --limit and --only flags. Write evals/results/summary.md: success rate, violations,
average tool calls, p50 and p95 latency, tokens, cost (actual and paid-price estimate,
stating the prices assumed).
```
**Run:** `python -m evals.run --limit 3`, check the three by hand, then `python -m evals.run`.
It needs at least 25 completed intents.

## Step 15: Hinglish

```
Read app/agent/. Reply in the user's language style, including Hinglish. Food words
like "teekha", "bina moongphali", "veg", "do plate" must work, and stated allergies
must reach the cart restrictions. Keep the confirmation gate strict: accept clear
"haan", "haan kar do"; reject "haan lekin...", "nahi", "ruko". Add gate tests for these.
Run all tests.
```

## Step 16: docs

```
Write README.md (setup, env variables, how to get a test token, MCP Inspector and
Cursor setup, live URL placeholder, eval results copied from evals/results/summary.md)
and ARCHITECTURE.md (diagram, guardrails in code, confirmation flow, why MCP alone
cannot prove a human said yes, how the agent decides to ask or act, one real eval
failure from the results and what was changed). Do not invent any number or result.
```