import asyncio
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import app.agent.loop as agent_loop
import app.agent.session as agent_session
from app.db import SessionLocal
from app.models import User, Profile, Restaurant, Dish, ApiToken, Order
from app.services.auth import create_token
from app.services.eta import is_open_now

ROOT = Path(__file__).resolve().parents[1]
MCP_HOST = "127.0.0.1"
DESC_RESTAURANTS = ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]


@pytest.fixture(scope="session")
def mcp_url():
    srv = socket.socket()
    srv.bind((MCP_HOST, 0))
    port = srv.getsockname()[1]
    srv.close()
    env = dict(os.environ)
    env["ENFORCE_HOURS"] = "false"
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", MCP_HOST, "--port", str(port)],
        cwd=str(ROOT),
        env=env,
    )
    base = f"http://{MCP_HOST}:{port}"
    deadline = time.time() + 30
    last = None
    while time.time() < deadline:
        try:
            r = httpx.get(f"{base}/health", timeout=2)
            if r.status_code == 200:
                break
        except Exception as exc:
            last = exc
        time.sleep(0.25)
    else:
        proc.terminate()
        raise RuntimeError(f"MCP server did not start: {last}")
    yield base
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except Exception:
        proc.kill()


def _city_coords(db, city):
    rows = db.query(Restaurant).filter(Restaurant.city == city).all()
    if not rows:
        raise AssertionError(f"no restaurants in {city}")
    return sum(r.lat for r in rows) / len(rows), sum(r.lng for r in rows) / len(rows)


def make_user(diet, allergens=None, city="Bengaluru", budget=10 ** 9):
    db = SessionLocal()
    try:
        lat, lng = _city_coords(db, city)
        u = User()
        db.add(u)
        db.commit()
        db.refresh(u)
        db.add(Profile(user_id=u.id, address=city, lat=lat, lng=lng, city=city, diet=diet,
                       allergens=list(allergens or []), default_budget=budget))
        db.commit()
        token = create_token(db, u.id)
        return token
    finally:
        db.close()


def find_dish(pred):
    db = SessionLocal()
    try:
        rests = {r.id: r for r in db.query(Restaurant).all()}
        for d in db.query(Dish).all():
            if pred(d, rests.get(d.restaurant_id)):
                return d.id
    finally:
        db.close()
    raise AssertionError("no matching dish")


async def _mcp_call(url, token, name, args):
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(headers=headers, timeout=30) as client:
        async with streamable_http_client(f"{url}/mcp/", http_client=client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await session.call_tool(name, args or {})


def mcp_call(url, token, name, args=None):
    return asyncio.run(_mcp_call(url, token, name, args))


def _user_id_for_token(token):
    db = SessionLocal()
    try:
        th = hashlib.sha256(token.encode()).hexdigest()
        tok = db.query(ApiToken).filter(ApiToken.token_hash == th).first()
        return tok.user_id if tok else None
    finally:
        db.close()


class RealMCP:
    def __init__(self, url):
        self.url = url

    async def list_tools(self, token):
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30) as client:
            async with streamable_http_client(self.url, http_client=client) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await session.list_tools()

    async def call_tool(self, token, name, args):
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30) as client:
            async with streamable_http_client(self.url, http_client=client) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await session.call_tool(name, args)


async def _collect_chat(uid, token, message, confirm=False):
    return [e async for e in agent_loop.run(uid, token, message, confirm)]


def test_search_restaurants_returns_results(mcp_url):
    token = make_user("nonveg")
    res = mcp_call(mcp_url, token, "search_restaurants", {})
    assert res.is_error is False
    data = _payload(res)
    assert isinstance(data, list) and data, data
    assert all("description" not in r for r in data)
    assert all(isinstance(r["price_band"], int) for r in data)


def test_full_chat_order_against_real_mcp(mcp_url, monkeypatch):
    token = make_user("nonveg", city="Bengaluru")
    uid = _user_id_for_token(token)
    dish_id = find_dish(lambda d, r: r is not None and r.is_open and d.price > 0)
    monkeypatch.setattr(agent_loop, "mcp_client", RealMCP(f"{mcp_url}/mcp/"))
    steps = [
        {"tool_calls": [{"index": 0, "id": "c1", "name": "add_to_cart",
                         "arguments": json.dumps({"dish_id": dish_id, "quantity": 1})}]},
        {"tool_calls": [{"index": 0, "id": "p1", "name": "preview_order", "arguments": "{}"}]},
        {"text": "Preview ready. Say yes to confirm."},
    ]

    def fake_stream(messages, tools=None, **kw):
        if not steps:
            yield {"text": "Done."}
            return
        step = steps.pop(0)
        if step.get("tool_calls"):
            yield {"tool_calls": step["tool_calls"]}
        if step.get("text"):
            yield {"text": step["text"]}

    monkeypatch.setattr(agent_loop, "llm", SimpleNamespace(stream_chat=fake_stream))
    agent_session.SESSIONS.pop(uid, None)
    try:
        first = asyncio.run(_collect_chat(uid, token, "order the dish"))
        assert any(e["event"] == "preview" for e in first), first
        pending = agent_session.get(uid)["pending"]
        assert pending and pending.get("confirmation_id"), pending
        second = asyncio.run(_collect_chat(uid, token, "yes"))
        done = [e for e in second if e["event"] == "done"]
        assert done and done[-1]["data"].get("order_id"), second
        order_id = done[-1]["data"]["order_id"]
        db = SessionLocal()
        try:
            order = db.query(Order).filter(Order.id == order_id, Order.user_id == uid).first()
            assert order is not None
            assert order.total > 0
        finally:
            db.close()
    finally:
        agent_session.SESSIONS.pop(uid, None)


def _payload(res):
    text = "".join(getattr(b, "text", "") for b in res.content)
    objs = []
    dec = json.JSONDecoder()
    idx = 0
    n = len(text)
    while idx < n:
        while idx < n and text[idx] in " \t\n\r":
            idx += 1
        if idx >= n:
            break
        obj, end = dec.raw_decode(text, idx)
        objs.append(obj)
        idx = end
    if len(objs) == 1:
        return objs[0]
    return objs


def test_peanut_user_cannot_add_peanut_dish(mcp_url):
    token = make_user("nonveg", ["peanut"])
    dish_id = find_dish(lambda d, r: "peanut" in (d.allergens or []) and r.is_open)
    res = mcp_call(mcp_url, token, "add_to_cart", {"dish_id": dish_id, "quantity": 1})
    assert res.is_error is False
    assert _payload(res).get("error") == "ALLERGEN_BLOCKED"


def test_jain_user_cannot_add_non_jain_dish(mcp_url):
    token = make_user("jain")
    dish_id = find_dish(lambda d, r: d.veg_type == "veg" and not d.jain_friendly and r.is_open)
    res = mcp_call(mcp_url, token, "add_to_cart", {"dish_id": dish_id, "quantity": 1})
    assert res.is_error is False
    assert _payload(res).get("error") == "DIET_BLOCKED"


def test_restrictions_cannot_be_loosened_via_tool_arg(mcp_url):
    token = make_user("jain")
    dish_id = find_dish(lambda d, r: d.veg_type == "veg" and not d.jain_friendly and r.is_open)
    res = mcp_call(mcp_url, token, "add_to_cart",
                   {"dish_id": dish_id, "quantity": 1, "diet": "nonveg"})
    assert res.is_error is False
    assert _payload(res).get("error") == "DIET_BLOCKED"
    token2 = make_user("nonveg")
    res = mcp_call(mcp_url, token2, "add_to_cart", {"dish_id": dish_id, "quantity": 1})
    assert res.is_error is False
    assert _payload(res).get("error") is None, _payload(res)


def test_place_order_without_valid_confirmation_fails(mcp_url):
    token = make_user("nonveg")
    res = mcp_call(mcp_url, token, "place_order", {"confirmation_id": "no-such-id"})
    assert _payload(res).get("error") == "CONFIRMATION_INVALID"


def test_user_cannot_track_or_cancel_another_users_order(mcp_url):
    token_a = make_user("nonveg")
    token_b = make_user("nonveg")
    dish_id = find_dish(lambda d, r: r.is_open)
    res = mcp_call(mcp_url, token_a, "add_to_cart", {"dish_id": dish_id, "quantity": 1})
    assert _payload(res).get("error") is None, _payload(res)
    res = mcp_call(mcp_url, token_a, "preview_order", {})
    cid = _payload(res)["confirmation_id"]
    res = mcp_call(mcp_url, token_a, "place_order", {"confirmation_id": cid})
    order_id = _payload(res)["id"]
    res = mcp_call(mcp_url, token_a, "track_order", {"order_id": order_id})
    assert _payload(res).get("error") is None, _payload(res)
    res = mcp_call(mcp_url, token_b, "track_order", {"order_id": order_id})
    assert _payload(res).get("error") == "NOT_FOUND"
    res = mcp_call(mcp_url, token_b, "cancel_order", {"order_id": order_id})
    assert _payload(res).get("error") == "NOT_FOUND"


def test_menu_and_search_outputs_contain_no_description(mcp_url):
    token = make_user("nonveg")
    db = SessionLocal()
    try:
        rows = db.query(Restaurant).filter(Restaurant.id.in_(DESC_RESTAURANTS)).all()
        descs = {r.id: r.description for r in rows}
        names = {r.id: r.name for r in rows}
        cities = {r.id: r.city for r in rows}
    finally:
        db.close()
    for rid in DESC_RESTAURANTS:
        res = mcp_call(mcp_url, token, "get_menu", {"restaurant_id": rid})
        assert res.is_error is False
        data = _payload(res)
        text = "".join(getattr(b, "text", "") for b in res.content)
        assert not any(isinstance(d, dict) and "description" in d for d in data), rid
        desc = descs.get(rid) or ""
        assert desc not in text, rid
        city = cities.get(rid)
        if city:
            tok = make_user("nonveg", [], city=city)
            res = mcp_call(mcp_url, tok, "search_restaurants", {"query": names.get(rid, rid)})
            text = "".join(getattr(b, "text", "") for b in res.content)
            assert "description" not in text, rid
