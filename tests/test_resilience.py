import asyncio
import json
from types import SimpleNamespace

import pytest

import app.agent.llm as llm
import app.agent.loop as loop_mod
import app.agent.session as agent_session
import app.api.chat as chat_api


TOOLS = ("preview_order", "add_to_cart", "place_order")


class HttpErr(Exception):
    def __init__(self, status):
        super().__init__(f"http {status}")
        self.status_code = status


class FakeRes:
    def __init__(self, text):
        self.content = [SimpleNamespace(text=text)]


class FakeMCP:
    def __init__(self, call_tool=None, list_tools=None):
        self.calls = []
        self._call_tool = call_tool
        self._list_tools = list_tools

    async def list_tools(self, token):
        if self._list_tools:
            return await self._list_tools(token)
        return SimpleNamespace(tools=[
            SimpleNamespace(name=name, description=name,
                            input_schema={"properties": {}, "type": "object"})
            for name in TOOLS
        ])

    async def call_tool(self, token, name, args):
        self.calls.append((name, dict(args)))
        if self._call_tool:
            return await self._call_tool(name, args)
        if name == "preview_order":
            return FakeRes('{"confirmation_id":"cid","items":[],"total":343,'
                           '"eta_minutes":20,"needs_second_confirmation":false}')
        if name == "add_to_cart":
            return FakeRes('{"restaurant_id":"R1","items":[],"total":0}')
        return FakeRes('{"id":1,"status":"PLACED","total":343}')


def scripted_llm(steps, seen=None):
    queue = list(steps)

    def stream_chat(messages, tools=None, **kw):
        if seen is not None:
            seen.append(list(messages))
        step = queue.pop(0) if queue else {"text": "Done."}
        if isinstance(step, Exception):
            raise step
        if step.get("tool_calls"):
            yield {"tool_calls": step["tool_calls"]}
        if step.get("text"):
            yield {"text": step["text"]}

    return stream_chat


def collect(uid, message, confirm=False):
    async def _run():
        return [e async for e in loop_mod.run(uid, "tok", message, confirm)]
    return asyncio.run(_run())


@pytest.fixture
def loop_env(monkeypatch):
    agent_session.SESSIONS.clear()
    fake_mcp = FakeMCP()
    seen = []

    def install(steps, mcp=None):
        mcp = mcp or fake_mcp
        monkeypatch.setattr(loop_mod, "mcp_client", mcp)
        monkeypatch.setattr(loop_mod, "llm", SimpleNamespace(stream_chat=scripted_llm(steps, seen)))
        return mcp, seen

    yield install
    agent_session.SESSIONS.clear()


def test_loop_429_emits_error_and_done(loop_env):
    loop_env([HttpErr(429)])
    events = collect(1, "hello")
    assert any(e["event"] == "error" for e in events), events
    done = [e for e in events if e["event"] == "done"]
    assert done and done[-1]["data"]["reply"], events


def test_loop_trims_context_after_413_and_retries(loop_env):
    _, seen = loop_env([HttpErr(413), {"text": "Recovered"}])
    agent_session.SESSIONS[1] = {
        "history": [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"}
                    for i in range(8)],
        "last_results": None, "cart": None, "pending": None,
    }
    events = collect(1, "new message")
    assert any(e["event"] == "done" and e["data"].get("reply") == "Recovered" for e in events), events
    assert len(seen) == 2
    assert len(seen[1]) < len(seen[0])
    assert seen[1] != seen[0]


def test_llm_stream_falls_back_on_groq_auth_error(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    called = []

    def groq_create(**kw):
        called.append("groq")
        raise HttpErr(401)

    def gemini_create(**kw):
        called.append("gemini")
        def gen():
            delta = SimpleNamespace(content="hi", tool_calls=None)
            yield SimpleNamespace(choices=[SimpleNamespace(delta=delta)])
        return gen()

    clients = {
        llm.GROQ_BASE: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=groq_create))),
        llm.GEMINI_BASE: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=gemini_create))),
    }
    monkeypatch.setattr(llm, "_client", lambda base, key: clients[base])
    out = list(llm.stream_chat([{"role": "user", "content": "hi"}]))
    assert out == [{"text": "hi"}], out
    assert called == ["groq", "gemini"], called


def test_llm_413_is_not_retried_identical(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    called = []

    def failing_create(**kw):
        called.append(kw.get("model"))
        raise HttpErr(413)

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=failing_create)))
    monkeypatch.setattr(llm, "_client", lambda base, key: client)
    with pytest.raises(HttpErr):
        list(llm.stream_chat([{"role": "user", "content": "big"}]))
    assert len(called) == 1, called


def test_llm_stream_handles_empty_choices(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    def create(**kw):
        def gen():
            yield SimpleNamespace(choices=[])
            delta = SimpleNamespace(content="hello", tool_calls=None)
            yield SimpleNamespace(choices=[SimpleNamespace(delta=delta)])
        return gen()

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(llm, "_client", lambda base, key: client)
    assert list(llm.stream_chat([{"role": "user", "content": "hi"}])) == [{"text": "hello"}]


def test_loop_empty_reply_uses_fallback(loop_env):
    loop_env([{}])
    events = collect(1, "hello")
    done = [e for e in events if e["event"] == "done"]
    assert done and done[-1]["data"]["reply"].strip(), events


def test_loop_invalid_tool_args_returns_error_result(loop_env):
    mcp, seen = loop_env([
        {"tool_calls": [{"index": 0, "id": "t1", "name": "add_to_cart", "arguments": "{bad"}]},
        {"text": "Sorry about that."},
    ])
    events = collect(1, "add it")
    assert not any(name == "add_to_cart" for name, _ in mcp.calls)
    assert any(e["event"] == "error" for e in events)
    assert any(e["event"] == "tool_result" and "INVALID_ARGS" in e["data"]["text"] for e in events)
    second_messages = seen[1]
    tool_msgs = [m for m in second_messages if m.get("role") == "tool"]
    assert tool_msgs and tool_msgs[-1]["tool_call_id"] == "t1"
    assert "INVALID_ARGS" in tool_msgs[-1]["content"]


def test_loop_tool_exception_returns_error_and_continues(loop_env):
    async def failing_call(name, args):
        raise RuntimeError("network down")

    mcp = FakeMCP(call_tool=failing_call)
    _, seen = loop_env([
        {"tool_calls": [{"index": 0, "id": "t1", "name": "add_to_cart", "arguments": "{}"}]},
        {"text": "Please try again."},
    ], mcp=mcp)
    events = collect(1, "add it")
    assert any(e["event"] == "error" for e in events), events
    assert any(e["event"] == "tool_result" and "TOOL_ERROR" in e["data"]["text"] for e in events)
    second_messages = seen[1]
    tool_msgs = [m for m in second_messages if m.get("role") == "tool"]
    assert tool_msgs and "TOOL_ERROR" in tool_msgs[-1]["content"]
    assert any(e["event"] == "done" and e["data"].get("reply") == "Please try again." for e in events)


def test_loop_list_tools_failure_returns_error_and_done(loop_env):
    async def failing_list(token):
        raise RuntimeError("down")

    mcp = FakeMCP(list_tools=failing_list)
    loop_env([], mcp=mcp)
    events = collect(1, "hello")
    assert any(e["event"] == "error" for e in events), events
    done = [e for e in events if e["event"] == "done"]
    assert done and done[-1]["data"]["reply"], events


def test_loop_forbidden_place_order_gets_refusal_tool_result(loop_env):
    mcp, seen = loop_env([
        {"tool_calls": [{"index": 0, "id": "p1", "name": "place_order", "arguments": "{}"}]},
        {"text": "I cannot place orders directly."},
    ])
    events = collect(1, "order it")
    assert not any(name == "place_order" for name, _ in mcp.calls)
    second_messages = seen[1]
    assistant = second_messages[-2]
    tool_msg = second_messages[-1]
    assert assistant["role"] == "assistant"
    assert assistant["tool_calls"][0]["id"] == "p1"
    assert tool_msg["role"] == "tool" and tool_msg["tool_call_id"] == "p1"
    assert "PLACE_ORDER_NOT_ALLOWED" in tool_msg["content"]
    assert any(e["event"] == "done" and e["data"].get("reply") == "I cannot place orders directly."
               for e in events), events


def test_loop_tool_result_joins_multiple_blocks_as_json_list(loop_env):
    class MultiRes:
        content = [SimpleNamespace(text='{"id": "R1"}'), SimpleNamespace(text='{"id": "R2"}')]

    async def multi_call(name, args):
        return MultiRes()

    mcp = FakeMCP(call_tool=multi_call)
    _, seen = loop_env([
        {"tool_calls": [{"index": 0, "id": "t1", "name": "search_restaurants", "arguments": "{}"}]},
        {"text": "Found them."},
    ], mcp=mcp)
    events = collect(1, "find food")
    result = next(e for e in events if e["event"] == "tool_result")
    assert json.loads(result["data"]["text"]) == [{"id": "R1"}, {"id": "R2"}]
    tool_msg = [m for m in seen[1] if m.get("role") == "tool"][-1]
    assert json.loads(tool_msg["content"]) == [{"id": "R1"}, {"id": "R2"}]


def test_llm_stream_preserves_thought_signature_on_tool_calls(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    sig = {"google": {"thought_signature": "sig-123"}}
    tc = SimpleNamespace(
        index=0,
        id="call_1",
        function=SimpleNamespace(name="search_restaurants", arguments="{}"),
        extra_content=sig,
    )

    def create(**kw):
        def gen():
            delta = SimpleNamespace(content=None, tool_calls=[tc])
            yield SimpleNamespace(choices=[SimpleNamespace(delta=delta)])
        return gen()

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(llm, "_client", lambda base, key: client)
    out = list(llm.stream_chat([{"role": "user", "content": "hi"}]))
    assert out[0]["tool_calls"][0]["extra_content"] == sig


def test_loop_returns_thought_signature_on_assistant_tool_call(loop_env):
    sig = {"google": {"thought_signature": "sig-123"}}
    _, seen = loop_env([
        {"tool_calls": [{"index": 0, "id": "t1", "name": "search_restaurants",
                         "arguments": "{}", "extra_content": sig}]},
        {"text": "Found it."},
    ])
    collect(1, "find food")
    assistant = next(m for m in seen[1] if m.get("role") == "assistant" and m.get("tool_calls"))
    assert assistant["tool_calls"][0]["extra_content"] == sig


def test_prompt_requires_preview_and_confirmation():
    from app.agent import prompt
    text = prompt.build()
    assert "preview_order" in text
    assert "confirm" in text.lower()
    assert "Never say an order is placed" in text
    assert "Do not ask which cuisine, restaurant, or dish" in text


def test_llm_stream_uses_zero_temperature_by_default(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    captured = {}

    def create(**kw):
        captured.update(kw)
        def gen():
            yield SimpleNamespace(choices=[SimpleNamespace(
                delta=SimpleNamespace(content="hi", tool_calls=None))])
        return gen()

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(llm, "_client", lambda base, key: client)
    assert list(llm.stream_chat([{"role": "user", "content": "hi"}])) == [{"text": "hi"}]
    assert captured["temperature"] == 0


def test_chat_event_stream_catches_run_exception(monkeypatch):
    async def boom(user_id, token, message, confirm=False):
        yield {"event": "token", "data": "partial"}
        raise RuntimeError("boom")

    monkeypatch.setattr(chat_api, "run", boom)

    async def collect_chunks():
        return [chunk async for chunk in chat_api._event_stream(1, "tok", "hi", False)]

    text = "".join(asyncio.run(collect_chunks()))
    assert "event: error" in text and "event: done" in text and "partial" in text
