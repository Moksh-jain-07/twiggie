import os
from mcp.client.streamable_http import streamable_http_client
from mcp import ClientSession

MCP_URL = os.getenv("MCP_URL", "http://127.0.0.1:8000/mcp")

async def list_tools(token):
    async with streamable_http_client(MCP_URL, headers={"Authorization": f"Bearer {token}"}) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await session.list_tools()

async def call_tool(token, name, args):
    async with streamable_http_client(MCP_URL, headers={"Authorization": f"Bearer {token}"}) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await session.call_tool(name, args)
