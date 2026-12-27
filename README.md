# Twiggy Genie

Order food in plain language, from Genie's web chat or any MCP client. The model suggests; code enforces diet, allergens, budget, opening hours and confirmation.

**Live app:** https://twiggie-4u7s.onrender.com
**MCP endpoint:** https://twiggie-4u7s.onrender.com/mcp (Streamable HTTP, bearer token per user)

The free instance sleeps when idle, so the first request can take about a minute.

## Get a test token

```bash
curl -X POST https://twiggie-4u7s.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Mumbai","budget":500}'
```

`diet` is `veg`, `jain`, `eggetarian` or `nonveg`. Each call creates a fresh user.

## Connect an MCP client

MCP Inspector: run `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter the endpoint and add the header `Authorization: Bearer <token>`.

Cursor:

```json
{"mcpServers": {"twiggy": {"url": "https://twiggie-4u7s.onrender.com/mcp",
  "headers": {"Authorization": "Bearer <token>"}}}}
```

Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.

`place_order` needs a `confirmation_id` from `preview_order` (valid 5 minutes, single use). Above ₹2000 the first preview returns no id; call again with `high_value_ack_total` set to the total.

## Run locally

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      # fill in DATABASE_URL and the LLM keys
python -m alembic upgrade head
python seed.py
cd web; npm install; npm run build; cd ..
python -m uvicorn app.main:app --port 8000
```

Tests: `python -m pytest`

## Evals

With the server running and `ENFORCE_HOURS=false`, run `python -m evals.run`. It sends the sample intents through Genie, answers "yes" once to a preview, and checks the database. It resumes after rate limits and writes the results below.

<!-- evals:start -->
- Intents completed: 22 of 40 (not run: 18)
- Task success: 19/22 (86%)
- Constraint violations: 0
- Average tool calls: 4.1
- Latency: p50 25.0s, p95 39.6s
- Cost: 0 (free tiers). Token usage is not measured, so no paid-price estimate.
- Failures: #6 no_order_placed; #19 no_refusal_or_alternative; #26 no_refusal_or_alternative
<!-- evals:end -->

## Known limitations

- Chat sessions and pending previews are held in memory and are lost on restart.
- An MCP server cannot prove a human said "yes" inside an outside client. Genie enforces this in code.
- Restaurants are closed outside their listed hours (IST), so most cannot take orders overnight.
- Free LLM tiers can rate limit the chat.
- Token usage and cost are not measured.

See [ARCHITECTURE.md](ARCHITECTURE.md) for design decisions.
