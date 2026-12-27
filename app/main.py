from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.api.auth import router as auth_router
from app.api.restaurants import router as rest_router
from app.api.cart_orders import router as cart_router
from app.api.chat import router as chat_router
from app.services.simulator import start_simulator
from app.mcp.server import mcp, create_mcp_app
from app.config import ALLOWED_HOSTS
from mcp.server.transport_security import TransportSecuritySettings

@asynccontextmanager
async def lifespan(app):
    start_simulator()
    async with mcp.session_manager.run():
        yield

app = FastAPI(title="Twiggy Genie", lifespan=lifespan)


class McpSlash:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] == "/mcp":
            scope = dict(scope, path="/mcp/", raw_path=b"/mcp/")
        await self.app(scope, receive, send)


app.add_middleware(McpSlash)
app.include_router(auth_router)
app.include_router(rest_router)
app.include_router(cart_router)
app.include_router(chat_router)

@app.get("/health")
def health():
    return {"status": "ok"}

from fastapi.staticfiles import StaticFiles
from pathlib import Path
...
app.mount("/mcp", create_mcp_app())

# serve web/dist
dist = Path("web/dist")
if dist.exists():
    app.mount("/", StaticFiles(directory=str(dist), html=True), name="web")