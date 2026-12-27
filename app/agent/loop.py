import json, time, logging
from app.agent import llm, mcp_client, session, prompt
from app.db import SessionLocal
from app.services import cart as cart_svc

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
    parts = []
    for c in getattr(res, "content", []) or []:
        t = getattr(c, "text", None)
        if t is None:
            t = str(c)
        if t:
            parts.append(t)
    if len(parts) > 1:
        parsed = []
        for p in parts:
            try:
                parsed.append(json.loads(p))
            except Exception:
                parsed = None
                break
        if parsed is not None:
            return json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))
    return "\n".join(parts)

def _clip_tool_text(text, limit=4000):
    if len(text) <= limit:
        return text
    try:
        data = json.loads(text)
    except Exception:
        data = None
    if isinstance(data, list):
        out = []
        for item in data:
            candidate = json.dumps(out + [item], ensure_ascii=False, separators=(",", ":"))
            if len(candidate) > limit and out:
                break
            out.append(item)
        return json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    cut = text.rfind("\n", 0, limit)
    return text[:cut if cut > 0 else limit]

def _status(e):
    return getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)

def _trim_context(messages):
    if len(messages) <= 2:
        trimmed = []
        for i, m in enumerate(messages):
            if i > 0 and isinstance(m.get("content"), str) and len(m["content"]) > 500:
                m = {**m, "content": m["content"][:500]}
            trimmed.append(m)
        return trimmed
    system = messages[0]
    tail = list(messages[1:])[-4:]
    while tail and tail[0].get("role") == "tool":
        tail.pop(0)
    if not tail:
        tail = [messages[-1]]
    trimmed = [system]
    for m in tail:
        if isinstance(m.get("content"), str) and len(m["content"]) > 1000:
            m = {**m, "content": m["content"][:1000]}
        trimmed.append(m)
    return trimmed

async def run(user_id, token, message, confirm=False):
    s = session.get(user_id)
    parsed_limits = cart_svc.parse_limits(message)
    if parsed_limits["allergens"] or parsed_limits["diet"] or parsed_limits["max_total"] is not None:
        db = SessionLocal()
        try:
            cart_svc.update_limits(db, user_id, **parsed_limits)
        finally:
            db.close()
    s["history"].append({"role": "user", "content": message})
    try:
        tools_resp = await mcp_client.list_tools(token)
        raw_tools = tools_resp.tools
    except Exception:
        log.exception("mcp list_tools failed")
        yield {"event": "error", "data": {"error": "mcp_unavailable"}}
        reply = "Sorry, the ordering service is unavailable. Please try again."
        s["history"].append({"role": "assistant", "content": reply})
        yield {"event": "done", "data": {"reply": reply}}
        return
    tools = []
    for t in raw_tools:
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
    ui_confirm = bool(confirm) and not msg_norm
    if s.get("pending") and (is_yes or ui_confirm):
        p = s["pending"]
        if p.get("high_value") and not p.get("acked"):
            args = {**p["args"], "high_value_ack_total": p["total"]}
            yield {"event": "tool_call", "data": {"id": "ack-preview", "name": "preview_order", "args": args}}
            try:
                res = await mcp_client.call_tool(token, "preview_order", args)
            except Exception:
                log.exception("ack preview failed")
                yield {"event": "error", "data": {"error": "tool_failed"}}
                yield {"event": "done", "data": {"reply": "Sorry, I could not refresh the order preview. Please try again."}}
                return
            text = _text(res)
            yield {"event": "tool_result", "data": {"name": "preview_order", "text": text, "args": args}}
            preview = _json(text)
            if isinstance(preview, dict):
                yield {"event": "preview", "data": preview}
                if preview.get("error"):
                    _clear_pending(s)
                else:
                    if preview.get("confirmation_id"):
                        p["confirmation_id"] = preview["confirmation_id"]
                    if preview.get("total") is not None:
                        try:
                            p["total"] = int(preview["total"])
                        except Exception:
                            pass
                    p["high_value"] = bool(preview.get("needs_second_confirmation"))
                    p["acked"] = bool(preview.get("confirmation_id")) and not p["high_value"]
            s["history"].append({"role": "assistant", "content": "Please confirm again."})
            yield {"event": "done", "data": {"reply": "Please confirm again to place the order."}}
            return
        cid = p.get("confirmation_id")
        if not cid:
            _clear_pending(s)
            reply = "Please request a fresh order preview."
            s["history"].append({"role": "assistant", "content": reply})
            yield {"event": "done", "data": {"reply": reply}}
            return
        place_args = {"confirmation_id": cid}
        yield {"event": "tool_call", "data": {"id": "place-order", "name": "place_order", "args": place_args}}
        try:
            res = await mcp_client.call_tool(token, "place_order", place_args)
        except Exception:
            log.exception("place_order failed")
            yield {"event": "error", "data": {"error": "tool_failed"}}
            yield {"event": "done", "data": {"reply": "Sorry, I could not place the order. Please try again."}}
            return
        text = _text(res)
        _clear_pending(s)
        s["history"].append({"role": "assistant", "content": text})
        try:
            cart_res = await mcp_client.call_tool(token, "view_cart", {})
            cart_text = _text(cart_res)
            cart_data = _json(cart_text)
            if isinstance(cart_data, dict) and "items" in cart_data:
                yield {"event": "cart", "data": cart_data}
        except Exception:
            log.exception("view_cart after place failed")
        data = _json(text)
        if isinstance(data, dict) and "items" in data:
            yield {"event": "cart", "data": data}
        order_id = data.get("id") if isinstance(data, dict) else None
        yield {"event": "done", "data": {"reply": text, "order_id": order_id}}
        return

    for round_ in range(8):
        text = ""
        calls = {}
        emitted = False
        for attempt in range(2):
            try:
                for chunk in llm.stream_chat(messages, tools=tools if round_ < 7 else None):
                    emitted = True
                    if chunk.get("text"):
                        text += chunk["text"]
                        yield {"event": "token", "data": chunk["text"]}
                    for tc in chunk.get("tool_calls") or []:
                        index = tc.get("index", 0)
                        c = calls.setdefault(index, {"index": index, "id": tc.get("id") or "", "name": tc.get("name") or "", "arguments": ""})
                        if tc.get("id"):
                            c["id"] = tc["id"]
                        if tc.get("name"):
                            c["name"] = tc["name"]
                        if tc.get("extra_content"):
                            c["extra_content"] = tc["extra_content"]
                        part = tc.get("arguments", "")
                        if not isinstance(part, str):
                            part = json.dumps(part)
                        c["arguments"] += part
                break
            except Exception as e:
                if _status(e) == 413 and attempt == 0 and not emitted:
                    trimmed = _trim_context(messages)
                    if trimmed != messages:
                        messages = trimmed
                        if len(s["history"]) > 4:
                            s["history"] = s["history"][-4:]
                        continue
                log.exception("llm stream failed")
                yield {"event": "error", "data": {"error": "llm_failed"}}
                reply = "Sorry, I couldn't reach the assistant. Please try again."
                s["history"].append({"role": "assistant", "content": reply})
                yield {"event": "done", "data": {"reply": reply}}
                return
        tool_calls = [calls[i] for i in sorted(calls)]
        msg = {"role": "assistant", "content": text}
        if tool_calls:
            msg["tool_calls"] = []
            for c in tool_calls:
                call = {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
                if c.get("extra_content"):
                    call["extra_content"] = c["extra_content"]
                msg["tool_calls"].append(call)
        messages.append(msg)
        if not tool_calls:
            if not text.strip():
                text = "Sorry, I didn't catch that. Could you tell me what you'd like to order?"
            s["history"].append({"role": "assistant", "content": text})
            yield {"event": "done", "data": {"reply": text}}
            return
        for tc in tool_calls:
            name = tc["name"]
            if name == "place_order":
                err_text = json.dumps({"error": "PLACE_ORDER_NOT_ALLOWED"})
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": err_text})
                continue
            try:
                args = json.loads(tc["arguments"] or "{}")
                if not isinstance(args, dict):
                    raise ValueError("arguments must be an object")
            except Exception:
                err_text = json.dumps({"error": "INVALID_ARGS"})
                yield {"event": "tool_call", "data": {"id": tc["id"] or f"tc-{round_}-{name}", "name": name, "args": {}}}
                yield {"event": "tool_result", "data": {"name": name, "text": err_text, "args": {}}}
                yield {"event": "error", "data": {"error": "invalid_tool_args", "tool": name}}
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": err_text})
                continue
            if name == "preview_order":
                args.pop("high_value_ack_total", None)
            if name in CART_TOOLS:
                _clear_pending(s)
            log.info("tool_call %s %s", name, args)
            yield {"event": "tool_call", "data": {"id": tc["id"] or f"tc-{round_}-{name}", "name": name, "args": args}}
            try:
                res = await mcp_client.call_tool(token, name, args)
                res_text = _text(res)
            except Exception:
                log.exception("tool call failed %s", name)
                err_text = json.dumps({"error": "TOOL_ERROR"})
                yield {"event": "tool_result", "data": {"name": name, "text": err_text, "args": args}}
                yield {"event": "error", "data": {"error": "tool_failed", "tool": name}}
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": err_text})
                continue
            yield {"event": "tool_result", "data": {"name": name, "text": res_text, "args": args}}
            if name == "preview_order":
                preview = _json(res_text)
                if isinstance(preview, dict):
                    yield {"event": "preview", "data": preview}
                    if preview.get("error"):
                        _clear_pending(s)
                    else:
                        total = preview.get("total")
                        try:
                            total = int(total) if total is not None else 0
                        except Exception:
                            total = 0
                        s["pending"] = {
                            "args": args,
                            "confirmation_id": preview.get("confirmation_id"),
                            "total": total,
                            "high_value": bool(preview.get("needs_second_confirmation")),
                            "acked": False,
                        }
            if name in CART_TOOLS:
                cart = _json(res_text)
                if isinstance(cart, dict) and "items" in cart:
                    yield {"event": "cart", "data": cart}
            s["last_results"] = res
            messages.append({"role": "tool", "tool_call_id": tc["id"], "content": _clip_tool_text(res_text)})
    yield {"event": "done", "data": {"reply": "I couldn't settle on a dish. Try naming a dish or raising your budget."}}
