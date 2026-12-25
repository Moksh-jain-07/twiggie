import json, time, logging
from app.agent import llm, mcp_client, session, prompt

log = logging.getLogger("agent.loop")
YES = {"yes", "confirm", "haan", "haan kar do"}
CART_TOOLS = ("add_to_cart", "update_cart", "remove_from_cart", "clear_cart", "view_cart")

def _clear_pending(s):
    s["pending"] = None

def _json(text):
    try:
        return json.loads(text)
    except Exception:
        return None

def _text(res):
    text = ""
    for c in getattr(res, "content", []) or []:
        text += getattr(c, "text", str(c))
    return text

async def run(user_id, token, message, confirm=False):
    s = session.get(user_id)
    s["history"].append({"role": "user", "content": message})
    tools_resp = await mcp_client.list_tools(token)
    tools = []
    for t in tools_resp.tools:
        if t.name == "place_order":
            continue
        schema = t.input_schema
        if t.name == "preview_order" and isinstance(schema, dict):
            props = dict(schema.get("properties", {}))
            props.pop("high_value_ack_total", None)
            schema = dict(schema)
            schema["properties"] = props
        tools.append({"type": "function", "function": {"name": t.name, "description": t.description, "parameters": schema}})
    messages = [{"role": "system", "content": prompt.build()}] + list(s["history"])

    # confirmation gate
    msg_norm = message.strip().lower()
    is_yes = msg_norm in YES
    if s.get("pending") and (confirm or is_yes):
        p = s["pending"]
        if p.get("high_value") and not p.get("acked"):
            args = {**p["args"], "high_value_ack_total": p["total"]}
            yield {"event": "tool_call", "data": {"id": "ack-preview", "name": "preview_order", "args": args}}
            res = await mcp_client.call_tool(token, "preview_order", args)
            text = _text(res)
            yield {"event": "tool_result", "data": {"name": "preview_order", "text": text, "args": args}}
            s["pending"]["acked"] = True
            preview = _json(text)
            if isinstance(preview, dict):
                yield {"event": "preview", "data": preview}
            s["history"].append({"role": "assistant", "content": "Please confirm again."})
            yield {"event": "done", "data": {"reply": "Please confirm again to place the order."}}
            return
        yield {"event": "tool_call", "data": {"id": "place-order", "name": "place_order", "args": p["args"]}}
        res = await mcp_client.call_tool(token, "place_order", p["args"])
        text = _text(res)
        _clear_pending(s)
        s["history"].append({"role": "assistant", "content": text})
        cart_res = await mcp_client.call_tool(token, "view_cart", {})
        cart_text = _text(cart_res)
        cart_data = _json(cart_text)
        if isinstance(cart_data, dict) and "items" in cart_data:
            yield {"event": "cart", "data": cart_data}
        data = _json(text)
        if isinstance(data, dict) and "items" in data:
            yield {"event": "cart", "data": data}
        order_id = data.get("id") if isinstance(data, dict) else None
        yield {"event": "done", "data": {"reply": text, "order_id": order_id}}
        return

    for round_ in range(8):
        text = ""
        calls = {}
        for chunk in llm.stream_chat(messages, tools=tools):
            if chunk.get("text"):
                text += chunk["text"]
                yield {"event": "token", "data": chunk["text"]}
            for tc in chunk.get("tool_calls", []):
                c = calls.setdefault(tc["index"], {"index": tc["index"], "id": tc.get("id") or "", "name": tc.get("name") or "", "arguments": ""})
                if tc.get("id"):
                    c["id"] = tc["id"]
                if tc.get("name"):
                    c["name"] = tc["name"]
                c["arguments"] += tc.get("arguments", "")
        tool_calls = [calls[i] for i in sorted(calls)]
        msg = {"role": "assistant", "content": text}
        if tool_calls:
            msg["tool_calls"] = [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}} for c in tool_calls]
        messages.append(msg)
        if not tool_calls:
            s["history"].append({"role": "assistant", "content": text})
            yield {"event": "done", "data": {"reply": text}}
            return
        for tc in tool_calls:
            name = tc["name"]
            args = json.loads(tc["arguments"] or "{}")
            if name == "place_order":
                continue
            if name == "preview_order":
                args.pop("high_value_ack_total", None)
            if name in CART_TOOLS:
                _clear_pending(s)
            log.info("tool_call %s %s", name, args)
            yield {"event": "tool_call", "data": {"id": tc["id"] or f"tc-{round_}-{name}", "name": name, "args": args}}
            res = await mcp_client.call_tool(token, name, args)
            res_text = _text(res)
            yield {"event": "tool_result", "data": {"name": name, "text": res_text, "args": args}}
            if name == "preview_order":
                total = args.get("total") or 0
                try:
                    total = int(total)
                except Exception:
                    total = 0
                s["pending"] = {"args": args, "total": total, "high_value": total > 2000, "acked": False}
                preview = _json(res_text)
                if isinstance(preview, dict):
                    yield {"event": "preview", "data": preview}
            if name in CART_TOOLS:
                cart = _json(res_text)
                if isinstance(cart, dict) and "items" in cart:
                    yield {"event": "cart", "data": cart}
            s["last_results"] = res
            messages.append({"role": "tool", "tool_call_id": tc["id"], "content": res_text[:2000]})
    yield {"event": "done", "data": {"reply": "Max rounds reached."}}
