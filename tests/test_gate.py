import asyncio, json
from types import SimpleNamespace
import pytest
import app.agent.session as session_mod
import app.agent.loop as loop_mod
import app.agent.llm as llm_mod
import app.agent.mcp_client as mcp_mod


def reset():
    session_mod.SESSIONS.clear()
    calls.clear()
    offered.clear()
    call_args.clear()
    preview_response.clear()


calls = {}
call_args = {}
preview_response = {}
offered = []


class FakeRes:
    def __init__(self, text):
        self.content = [SimpleNamespace(text=text)]


async def fake_list_tools(token):
    return SimpleNamespace(tools=[
        SimpleNamespace(name="preview_order", description="p", input_schema={"properties": {}, "type": "object"}),
        SimpleNamespace(name="add_to_cart", description="a", input_schema={"properties": {}, "type": "object"}),
        SimpleNamespace(name="place_order", description="must be filtered", input_schema={"properties": {}, "type": "object"}),
    ])


async def fake_call_tool(token, name, args):
    calls[name] = calls.get(name, 0) + 1
    call_args.setdefault(name, []).append(dict(args))
    if name == "preview_order":
        data = {
            "confirmation_id": "cid", "items": [], "total": 343, "eta_minutes": 20,
            "needs_second_confirmation": False,
        }
        data.update(preview_response)
        if data.get("needs_second_confirmation"):
            data.pop("confirmation_id", None)
        return FakeRes(json.dumps(data))
    if name == "place_order":
        return FakeRes(json.dumps({"id": 1, "status": "PLACED", "total": 343}))
    if name == "view_cart":
        return FakeRes(json.dumps({"restaurant_id": "R1", "items": [], "total": 0}))
    return FakeRes("{}")


def script(events):
    idx = {"n": 0}
    def gen(messages, tools=None, **kw):
        offered.append([t["function"]["name"] for t in (tools or [])])
        e = events[idx["n"]]
        idx["n"] += 1
        if e.get("tool_calls"):
            yield {"tool_calls": e["tool_calls"]}
        if e.get("text"):
            yield {"text": e["text"]}
    return gen


async def _collect(user_id, token, message, confirm=False):
    return [e async for e in loop_mod.run(user_id, token, message, confirm)]


def run(user_id, token, message, confirm=False):
    return asyncio.run(_collect(user_id, token, message, confirm))


def pending():
    return session_mod.SESSIONS.get(1, {}).get("pending")


_ORIG_STREAM_CHAT = llm_mod.stream_chat


@pytest.fixture(autouse=True)
def _patch_dependencies(monkeypatch):
    monkeypatch.setattr(loop_mod.mcp_client, "list_tools", fake_list_tools)
    monkeypatch.setattr(loop_mod.mcp_client, "call_tool", fake_call_tool)
    yield
    llm_mod.stream_chat = _ORIG_STREAM_CHAT


def test_no_order_without_yes():
    reset()
    llm_mod.stream_chat = script([
        {"tool_calls": [{"index": 0, "id": "t1", "name": "preview_order", "arguments": "{}"}]},
        {"text": "Preview ready. Say yes to confirm."},
    ])
    evs = list(run(1, "tok", "order food", confirm=False))
    assert calls.get("place_order", 0) == 0, calls
    assert calls.get("preview_order", 0) == 1, calls
    assert pending() is not None
    kinds = [e["event"] for e in evs]
    assert "preview" in kinds and "done" in kinds, kinds


def test_yes_but_not_clear_does_not_order():
    reset()
    session_mod.SESSIONS[1] = {"history": [], "last_results": None, "cart": None,
                               "pending": {"args": {}, "total": 343, "high_value": False, "acked": False}}
    llm_mod.stream_chat = script([{"text": "ok"}])
    evs = list(run(1, "tok", "yes but make it two", confirm=False))
    assert calls.get("place_order", 0) == 0, calls
    assert pending() is not None  # still pending


def test_cart_change_clears_pending():
    reset()
    session_mod.SESSIONS[1] = {"history": [], "last_results": None, "cart": None,
                               "pending": {"args": {}, "total": 343, "high_value": False, "acked": False}}
    llm_mod.stream_chat = script([
        {"tool_calls": [{"index": 0, "id": "t2", "name": "add_to_cart", "arguments": "{}"}]},
        {"text": "cart updated"},
    ])
    evs = list(run(1, "tok", "add a dish", confirm=False))
    assert pending() is None, "cart change must clear pending"
    assert calls.get("place_order", 0) == 0, calls
    # now a plain yes should not resurrect the old pending order
    llm_mod.stream_chat = script([{"text": "ok"}])
    evs = list(run(1, "tok", "yes", confirm=False))
    assert calls.get("place_order", 0) == 0, calls


def test_above_2000_needs_two_yeses():
    reset()
    session_mod.SESSIONS[1] = {"history": [], "last_results": None, "cart": None,
                               "pending": {"args": {}, "total": 2500, "high_value": True, "acked": False}}
    llm_mod.stream_chat = script([{"text": "Please confirm again."}])
    evs = list(run(1, "tok", "yes", confirm=False))
    assert calls.get("place_order", 0) == 0, calls
    assert calls.get("preview_order", 0) == 1, calls  # re-preview with ack
    assert pending()["acked"] is True
    kinds = [e["event"] for e in evs]
    assert "preview" in kinds, kinds
    # second yes places the order
    llm_mod.stream_chat = script([{"text": "Order placed."}])
    evs = list(run(1, "tok", "yes", confirm=False))
    assert calls.get("place_order", 0) == 1, calls
    assert pending() is None


def test_place_order_never_offered_to_model():
    reset()
    llm_mod.stream_chat = script([{"text": "I can help."}])
    list(run(1, "tok", "hello", confirm=False))
    assert "place_order" not in offered[0], offered[0]


def test_pending_uses_preview_result_not_model_args():
    reset()
    preview_response.update({"total": 2500, "needs_second_confirmation": True})
    llm_mod.stream_chat = script([
        {"tool_calls": [{"index": 0, "id": "t1", "name": "preview_order",
                         "arguments": json.dumps({"total": 100, "high_value_ack_total": 100})}]},
        {"text": "Preview ready. Say yes."},
    ])
    run(1, "tok", "order food", confirm=False)
    p = pending()
    assert p is not None
    assert p["total"] == 2500, p
    assert p["high_value"] is True, p
    assert not p.get("confirmation_id"), p
    assert "high_value_ack_total" not in call_args["preview_order"][0]
    preview_response.update({"confirmation_id": "cid-real", "total": 2500,
                             "needs_second_confirmation": False})
    llm_mod.stream_chat = script([])
    run(1, "tok", "yes")
    p = pending()
    assert p is not None and p["acked"] is True, p
    assert p["confirmation_id"] == "cid-real", p
    assert call_args["preview_order"][-1]["high_value_ack_total"] == 2500
    llm_mod.stream_chat = script([])
    run(1, "tok", "yes")
    assert call_args["place_order"][-1] == {"confirmation_id": "cid-real"}


def test_place_uses_confirmation_id_from_preview_result():
    reset()
    llm_mod.stream_chat = script([
        {"tool_calls": [{"index": 0, "id": "t1", "name": "preview_order", "arguments": "{}"}]},
        {"text": "Confirm?"},
    ])
    run(1, "tok", "order", confirm=False)
    assert pending()["confirmation_id"] == "cid"
    llm_mod.stream_chat = script([])
    run(1, "tok", "yes")
    assert call_args["place_order"][-1] == {"confirmation_id": "cid"}


def set_pending():
    session_mod.SESSIONS[1] = {"history": [], "last_results": None, "cart": None,
                               "pending": {"args": {}, "confirmation_id": "cid",
                                           "total": 343, "high_value": False, "acked": False}}


def test_confirm_button_still_places_order():
    reset()
    set_pending()
    llm_mod.stream_chat = script([])
    evs = run(1, "tok", "", confirm=True)
    assert calls.get("place_order", 0) == 1, calls
    assert call_args["place_order"][-1] == {"confirmation_id": "cid"}
    assert pending() is None
    assert any(e["event"] == "done" and e["data"].get("order_id") == 1 for e in evs), evs


def test_confirm_true_with_negative_message_does_not_order():
    for message in ("nahi", "ruko", "nahi karo", "haan lekin..."):
        reset()
        set_pending()
        llm_mod.stream_chat = script([{"text": "Okay, I will wait."}])
        evs = run(1, "tok", message, confirm=True)
        assert calls.get("place_order", 0) == 0, (message, calls)
        assert any(e["event"] == "done" for e in evs), evs
