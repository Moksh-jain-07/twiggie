import json, time, logging
from app.agent import llm, mcp_client, session, prompt

log = logging.getLogger("agent.loop")

async def run(user_id, token, message):
    s = session.get(user_id)
    s["history"].append({"role": "user", "content": message})
    tools_resp = await mcp_client.list_tools(token)
    tools = [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.inputSchema}} for t in tools_resp.tools]
    messages = [{"role": "system", "content": prompt.build()}] + list(s["history"])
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
            log.info("tool_call %s %s", name, args)
            res = await mcp_client.call_tool(token, name, args)
            text = ""
            for c in getattr(res, "content", []) or []:
                text += getattr(c, "text", str(c))
            s["last_results"] = res
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": text[:2000]})
    return "Max rounds reached."
