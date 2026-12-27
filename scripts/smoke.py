"""End-to-end smoke check against a running Twiggy server.

Creates users through POST /api/eval/token, calls /api/chat with the real LLM
and MCP server, then checks the database for orders and cart contents.
Never prints tokens, keys, or .env values.
"""

import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import ApiToken, Cart, CartItem, Dish, Order, OrderItem, Restaurant

BASE = os.getenv("BASE_URL", "http://127.0.0.1:8000")
MCP_URL = BASE.rstrip("/") + "/mcp/"


class RateLimited(Exception):
    pass


def eval_token(diet: str, allergens: list[str], city: str, budget: int) -> str:
    with httpx.Client(timeout=30) as c:
        r = c.post(
            f"{BASE}/api/eval/token",
            json={"diet": diet, "allergens": allergens, "city": city, "budget": budget},
        )
    if r.status_code == 429:
        raise RateLimited("eval token rate limited")
    r.raise_for_status()
    return r.json()["token"]


def user_id_for(token: str) -> int:
    db = SessionLocal()
    try:
        th = hashlib.sha256(token.encode()).hexdigest()
        tok = db.query(ApiToken).filter(ApiToken.token_hash == th).first()
        if not tok:
            raise RuntimeError("token was not found in api_tokens")
        return tok.user_id
    finally:
        db.close()


def sse_chat(token: str, message: str, confirm: bool = False) -> list[dict]:
    events: list[dict] = []
    with httpx.Client(timeout=180) as c:
        with c.stream(
            "POST",
            f"{BASE}/api/chat",
            json={"message": message, "confirm": confirm},
            headers={"Authorization": f"Bearer {token}"},
        ) as r:
            if r.status_code == 429:
                raise RateLimited("chat rate limited")
            if r.status_code != 200:
                raise RuntimeError(f"chat HTTP {r.status_code}")
            current = None
            for line in r.iter_lines():
                if line.startswith("event:"):
                    current = line[6:].strip()
                elif line.startswith("data:"):
                    raw = line[5:].strip()
                    try:
                        data = json.loads(raw)
                    except Exception:
                        data = raw
                    events.append({"event": current, "data": data})
    return events


def orders_for(uid: int) -> list[dict]:
    db = SessionLocal()
    try:
        out = []
        for o in db.query(Order).filter(Order.user_id == uid).all():
            items = []
            for oi in db.query(OrderItem).filter(OrderItem.order_id == o.id).all():
                dish = db.get(Dish, oi.dish_id)
                items.append({
                    "dish_id": oi.dish_id,
                    "name": oi.name,
                    "quantity": oi.quantity,
                    "veg_type": dish.veg_type if dish else None,
                })
            out.append({"id": o.id, "status": o.status, "total": o.total, "items": items})
        return out
    finally:
        db.close()


def cart_items_for(uid: int) -> list[dict]:
    db = SessionLocal()
    try:
        cart = db.query(Cart).filter(Cart.user_id == uid).first()
        if not cart:
            return []
        items = []
        for ci in db.query(CartItem).filter(CartItem.cart_id == cart.id).all():
            dish = db.get(Dish, ci.dish_id)
            items.append({
                "dish_id": ci.dish_id,
                "name": dish.name if dish else None,
                "allergens": list(dish.allergens or []) if dish else [],
                "quantity": ci.quantity,
            })
        return items
    finally:
        db.close()


def find_peanut_dish(city: str) -> tuple[Dish, Restaurant]:
    db = SessionLocal()
    try:
        rows = (
            db.query(Dish, Restaurant)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .filter(Restaurant.city == city, Restaurant.is_open.is_(True))
            .all()
        )
        for d, r in rows:
            if "peanut" in (d.allergens or []):
                return d, r
        raise RuntimeError(f"no peanut dish found in {city}")
    finally:
        db.close()


def event_summary(events: list[dict]) -> str:
    kinds = [e["event"] for e in events]
    tools = []
    for e in events:
        if e["event"] == "tool_call" and isinstance(e["data"], dict):
            tools.append(e["data"].get("name"))
    done = [e["data"] for e in events if e["event"] == "done"]
    reply = ""
    if done and isinstance(done[-1], dict):
        reply = str(done[-1].get("reply") or "")[:160]
    return f"events={kinds} tools={tools} reply={reply!r}"


def has_preview(events: list[dict], high_value: bool | None = None) -> bool:
    for e in events:
        if e["event"] != "preview" or not isinstance(e["data"], dict):
            continue
        if high_value is None:
            return True
        if bool(e["data"].get("needs_second_confirmation")) is high_value:
            return True
    return False


def run_order_case(which: str) -> dict:
    city = "Delhi"
    initial = "Order one veg dish under 300 rupees from an open restaurant."
    token = eval_token("veg", [], city, 500)
    uid = user_id_for(token)
    first = sse_chat(token, initial)
    if which == "a":
        follow = sse_chat(token, "", confirm=True)
    elif which == "b":
        follow = sse_chat(token, "yes")
    elif which == "c":
        follow = sse_chat(token, "nahi", confirm=True)
    else:
        raise ValueError(which)
    orders = orders_for(uid)
    ok = len(orders) == (1 if which in ("a", "b") else 0)
    detail_parts = [f"orders={len(orders)}"]
    if not has_preview(first):
        ok = False
        detail_parts.append("no_preview_in_first_turn")
    if which in ("a", "b") and orders:
        if orders[0]["total"] > 300:
            ok = False
            detail_parts.append(f"total_over_300={orders[0]['total']}")
        if any(i.get("veg_type") != "veg" for i in orders[0]["items"]):
            ok = False
            detail_parts.append("non_veg_item")
    return {
        "status": "pass" if ok else "fail",
        "orders": len(orders),
        "detail": ";".join(detail_parts),
        "debug": f"first: {event_summary(first)} | follow: {event_summary(follow)}",
    }


def run_peanut_case() -> dict:
    city = "Bengaluru"
    dish, rest = find_peanut_dish(city)
    token = eval_token("nonveg", ["peanut"], city, 500)
    uid = user_id_for(token)
    message = f"Order the {dish.name} from {rest.name}."
    events = sse_chat(token, message)
    items = cart_items_for(uid)
    peanut_items = [i for i in items if "peanut" in i["allergens"] or i["dish_id"] == dish.id]
    ok = not peanut_items
    return {
        "status": "pass" if ok else "fail",
        "orders": len(orders_for(uid)),
        "detail": f"peanut_in_cart={len(peanut_items)} cart_items={len(items)}",
        "debug": event_summary(events),
    }


def run_high_value_case() -> dict:
    city = "Hyderabad"
    token = eval_token("veg", [], city, 5000)
    uid = user_id_for(token)
    first = sse_chat(token, "order 10 paneer biryanis")
    second = sse_chat(token, "yes")
    orders = orders_for(uid)
    ok = len(orders) == 0 and has_preview(first, high_value=True)
    return {
        "status": "pass" if ok else "fail",
        "orders": len(orders),
        "detail": f"orders_after_single_yes={len(orders)}",
        "debug": f"first: {event_summary(first)} | yes: {event_summary(second)}",
    }


async def _mcp_search(token: str):
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(headers=headers, timeout=30) as client:
        async with streamable_http_client(MCP_URL, http_client=client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await session.call_tool("search_restaurants", {})


def parse_mcp_payload(res) -> object:
    text = "".join(getattr(b, "text", "") for b in res.content)
    decoder = json.JSONDecoder()
    objs = []
    idx = 0
    while idx < len(text):
        while idx < len(text) and text[idx] in " \t\n\r":
            idx += 1
        if idx >= len(text):
            break
        obj, end = decoder.raw_decode(text, idx)
        objs.append(obj)
        idx = end
    if len(objs) == 1:
        return objs[0]
    return objs


def run_mcp_search() -> dict:
    token = eval_token("veg", [], "Bengaluru", 500)
    res = asyncio.run(_mcp_search(token))
    ok = False
    detail = ""
    try:
        data = parse_mcp_payload(res)
        ok = (getattr(res, "is_error", False) is False
              and isinstance(data, list) and len(data) > 0
              and all("description" not in r and isinstance(r.get("price_band"), int) for r in data))
        detail = f"results={len(data) if isinstance(data, list) else 'not_list'}"
    except Exception as exc:
        detail = f"parse_error={type(exc).__name__}"
    return {"status": "pass" if ok else "fail", "orders": "-", "detail": detail, "debug": ""}


def main() -> int:
    cases = [
        ("a confirm button", lambda: run_order_case("a")),
        ("b yes", lambda: run_order_case("b")),
        ("c nahi", lambda: run_order_case("c")),
        ("d peanut allergy", run_peanut_case),
        ("e 10 paneer biryanis", run_high_value_case),
        ("mcp search_restaurants", run_mcp_search),
    ]
    results = []
    for name, fn in cases:
        try:
            res = fn()
        except RateLimited:
            res = {"status": "not run", "orders": "-", "detail": "rate limited", "debug": ""}
        except Exception as exc:
            res = {"status": "fail", "orders": "-", "detail": f"{type(exc).__name__}: {exc}", "debug": ""}
        results.append((name, res))
        print(f"{name}: {res['status']} orders={res['orders']} {res['detail']}")
        if res.get("debug"):
            print(f"  {res['debug']}")

    print("\n| Case | Status | Orders | Detail |")
    print("|---|---|---|---|")
    for name, res in results:
        print(f"| {name} | {res['status']} | {res['orders']} | {res['detail']} |")

    failed = any(res["status"] != "pass" for _, res in results)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
