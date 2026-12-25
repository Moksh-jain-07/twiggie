import os
import httpx
from mcp.client.streamable_http import streamable_http_client
from mcp import ClientSession

MCP_URL = os.getenv("MCP_URL", "http://127.0.0.1:8000/mcp").rstrip("/") + "/"


async def list_tools(token):
    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30) as client:
        async with streamable_http_client(MCP_URL, http_client=client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await session.list_tools()


async def call_tool(token, name, args):
    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30) as client:
        async with streamable_http_client(MCP_URL, http_client=client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await session.call_tool(name, args)
