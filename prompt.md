# Twiggy Genie: Day 2 prompts for opencode

## Step 6: guardrails

```
Read AGENTS.md. Add app/services/guardrails.py with one function
check_dish(restrictions, dish) that returns a reason if blocked, else None.
Diet: veg allows veg_type veg; jain needs veg AND jain_friendly; eggetarian allows
veg and egg; nonveg allows all. Any allergen overlap blocks.
Add to carts (with an Alembic migration): extra_allergens, stricter_diet, max_total.
Restrictions = profile plus these; they can only make it stricter, never looser.
Use check_dish in search, menu, add to cart and order creation. Search hides blocked
dishes. Menu lists them separately with the reason.
Add tests for every diet and for allergen overlap.
```
**Check:** `python -m alembic upgrade head`, `python -m pytest`.

## Step 7: confirmation flow

```
Read AGENTS.md. Add a confirmations table (id random token, user_id, cart_hash,
total, expires_at, used_at) with a migration, and app/services/confirm.py.
preview(user): re-check guardrails, open restaurant and non-empty cart. If max_total
was given and total exceeds it, refuse. If total is over the profile's default budget,
only add a warning. Return items, total, ETA and confirmation_id valid 5 minutes.
If total > 2000: return needs_second_confirmation and NO id, unless the call passes
high_value_ack_total equal to the total.
place(user, confirmation_id): consume with one atomic UPDATE ... WHERE id, user_id,
used_at IS NULL, expires_at > now RETURNING, in the same transaction as creating the
order. Reject if the cart hash changed. Re-check guardrails and open hours.
This must be the ONLY way to create an order: remove the old direct create-order
route and add preview and place routes.
Tests: missing, expired, reused, another user's and stale ids; two simultaneous
place calls create one order; totals of 2000 and 2001.
```
**Check:** `python -m alembic upgrade head`, `python -m pytest`.

## Step 8: MCP server

```
Read AGENTS.md. Add app/mcp/ using the official `mcp` Python SDK. First check the
installed version and use that version's API (v2 uses `from mcp.server import
MCPServer`, not FastMCP). Pin the version in requirements.txt.
Streamable HTTP, stateless, at /mcp, mounted in the FastAPI app. The app lifespan
must run mcp.session_manager.run(). Keep the order simulator running too. Mount
after all other routes. Read ALLOWED_HOSTS from config into TransportSecuritySettings.
Auth: a TokenVerifier using our api_tokens table. Get the user from the access token,
never from a tool argument.
Tools, with Pydantic input and output models, calling the existing services:
search_restaurants(query, cuisine, diet, exclude_allergens, max_price, min_rating,
max_eta, spice) top 5; get_menu(restaurant_id); add_to_cart(dish_id, quantity,
exclude_allergens, diet) where quantity is absolute and 0 removes; view_cart();
preview_order(max_total, high_value_ack_total); place_order(confirmation_id);
track_order(order_id); cancel_order(order_id).
Return clear error codes: ALLERGEN_BLOCKED, DIET_BLOCKED, CLOSED, BUDGET_EXCEEDED,
CONFIRMATION_INVALID. Never return restaurant descriptions.
No tool may change profile, address or allergens.
```
**Check:** see "Test with MCP Inspector" below.

## Step 9: safety tests

```
Read AGENTS.md. Add tests that call the MCP tools: a peanut user cannot add a peanut
dish; a jain user cannot add a non-jain dish; place_order without a valid id fails;
user A cannot track or cancel user B's order; outputs for restaurants R007, R023,
R041, R058, R077, R096, R111, R118 contain no description text.
Fix any failure in the code, not in the test.
```
**Check:** `python -m pytest` passes.

## Step 10: deploy files

```
Read AGENTS.md. Prepare a Render web service deploy: pin the Python version, confirm
requirements.txt is complete, add GET /health, and write README.md with setup, how to
get a test token from /api/eval/token, and how to connect MCP Inspector and Cursor.
```

---

## Test with MCP Inspector

Needs Node.js. Start the server, then in a second terminal:

```powershell
npx @modelcontextprotocol/inspector
```

Choose **Streamable HTTP**, URL `http://127.0.0.1:8000/mcp`, and add the header
`Authorization: Bearer <token from /api/eval/token>`.

Run: search → get menu → add to cart → preview → place → track.

## Deploy on Render (after Step 10)

1. Push to GitHub.
2. On render.com: **New → Web Service**, pick the repo.
3. Build: `pip install -r requirements.txt && alembic upgrade head`
4. Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
5. Environment: `DATABASE_URL`, `ENFORCE_HOURS=true`,
   `ALLOWED_HOSTS=<your-app>.onrender.com`
6. Open `/health`, then repeat the Inspector test on `https://<your-app>.onrender.com/mcp`.

Your data is already in Neon, so there is no need to seed again.
A free Render service sleeps when idle, so the first request can be slow.