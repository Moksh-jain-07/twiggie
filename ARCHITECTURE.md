# Architecture

```
React ──SSE──► /api/chat (Genie) ──MCP over HTTP──► /mcp
  │                                                   │
  └──REST──► /api/*  ──► services + guardrails ◄──────┘ ──► Postgres (Neon)
                                  ▲
                          order simulator (thread)
```

One FastAPI service. Genie calls the same MCP tools as outside clients, with the logged-in user's token. The LLM is Groq with a Gemini fallback.

## Guardrails in code

- One `check_dish` function applies diet and allergens in search, the cart, preview and place.
- Limits said in chat ("no peanuts", "under 300") are parsed by code, stored on the cart and can only tighten the profile.
- Restaurant descriptions, which include prompt injections in the dataset, are never returned by any tool.
- No tool can change the address, diet or allergens.

## Confirmation

`preview_order` re-checks the cart and issues an id bound to the user and a hash of the cart. `place_order` consumes it with one atomic `UPDATE ... RETURNING`, then re-checks hours, guardrails, budget, total and hash. In Genie the model never sees `place_order`: code calls it only after the Confirm button or a clear "yes" or "haan". Above ₹2000 it takes two.

The id lives in code because a prompt can be ignored or injected, while a database check cannot be talked round.

## Ask or act

Genie is prompted to act when any food, budget or diet can be inferred, and to ask one question when nothing can ("something nice", or "make it two" with an empty cart). This rule is in the prompt, so it is the least guaranteed behaviour. The preview step catches wrong guesses.

## ETA

Longest preparation time in the cart plus straight-line distance at 25 km/h.

## Failures found and fixed

- **Spicy searches looped until the agent gave up.** `spice` was compared as text with a numeric level, so results were always empty, and search returned no dishes. The model repeated the search 8 times. Search now takes a numeric level and returns matching dishes with ids.
- **Chat orders could not be placed**, although tests with a fake model passed: the agent did not pass the confirmation id to `place_order`. It now takes the id from the preview result.
- **`POST /mcp` returned 405** once the web app was mounted at `/`. A small middleware now routes `/mcp` to the MCP app.
