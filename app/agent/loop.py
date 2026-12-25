import json, time, logging, re
from app.agent import llm, mcp_client, session, prompt

log = logging.getLogger("agent.loop")
YES = {"yes", "confirm", "haan", "haan kar do"}

def _clear_pending(s):
    s["pending"] = None

async def run(user_id, token, message, confirm=False):
    s = session.get(user_id)
    s["history"].append({"role": "user", "content": message})
    tools_resp = await mcp_client.list_tools(token)
    tools = []
    for t in tools_resp.tools:
        if t.name == "place_order":
            continue
        schema = t.inputSchema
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
            # call preview with ack
            res = await mcp_client.call_tool(token, "preview_order", {**p["args"], "high_value_ack_total": p["total"]})
            text = _text(res)
            s["pending"]["acked"] = True
            s["history"].append({"role": "assistant", "content": "Please confirm again."})
            return "Please confirm again to place the order."
        # place order
        res = await mcp_client.call_tool(token, "place_order", p["args"])
        text = _text(res)
        _clear_pending(s)
        s["history"].append({"role": "assistant", "content": text})
        return text

    for round_ in range(8):
        r = llm.chat(messages, tools=tools)
        msg = r.choices[0].message
        messages.append(msg.model_dump(exclude_none=True))
        if not msg.tool_calls:
            s["history"].append({"role": "assistant", "content": msg.content})
            return msg.content
        for tc in msg.tool_calls:
            name = tc.function.name
            args = json.loads(tc.function.arguments or "{}")
            if name == "place_order":
                continue
            if name == "preview_order":
                args.pop("high_value_ack_total", None)
            # cart changes clear pending
            if name in ("add_to_cart", "update_cart", "remove_from_cart", "clear_cart"):
                _clear_pending(s)
            log.info("tool_call %s %s", name, args)
            res = await mcp_client.call_tool(token, name, args)
            text = _text(res)
            if name == "preview_order":
                total = args.get("total") or 0
                try:
                    total = int(total)
                except Exception:
                    total = 0
                s["pending"] = {"args": args, "total": total, "high_value": total > 2000, "acked": False}
            s["last_results"] = res
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": text[:2000]})
    return "Max rounds reached."

def _text(res):
    text = ""
    for c in getattr(res, "content", []) or []:
        text += getattr(c, "text", str(c))
    return text
