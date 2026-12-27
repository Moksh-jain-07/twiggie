# Twiggy Genie

Food delivery backend (FastAPI, SQLAlchemy, Postgres).

## Setup

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
# edit .env with DATABASE_URL etc.
python -m alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Health check: `GET /health`.

## Test token

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/eval/token `
  -H "Content-Type: application/json" `
  -d '{"diet":"veg","allergens":[],"city":"Hyderabad","budget":500}'
```

Use the returned token as `Authorization: Bearer <token>`.

## MCP Inspector

Start the server, then in another terminal:

```powershell
npx @modelcontextprotocol/inspector
```

Choose Streamable HTTP, URL `http://127.0.0.1:8000/mcp`, header `Authorization: Bearer <token>`.

## Cursor

Add to MCP settings:

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "http://127.0.0.1:8000/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```
