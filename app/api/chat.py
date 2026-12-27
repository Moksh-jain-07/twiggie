import json
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from app.api.auth import current_user
from app.agent.loop import run

router = APIRouter(prefix="/api")

class ChatIn(BaseModel):
    message: str
    confirm: bool = False

async def _event_stream(user_id: int, token: str, message: str, confirm: bool):
    try:
        async for ev in run(user_id, token, message, confirm):
            yield f"event: {ev['event']}\ndata: {json.dumps(ev['data'], ensure_ascii=False)}\n\n"
    except Exception:
        yield 'event: error\ndata: {"error": "chat_failed"}\n\n'
        yield 'event: done\ndata: {"reply": "Sorry, something went wrong. Please try again."}\n\n'

@router.post("/chat")
async def chat(body: ChatIn, request: Request, user=Depends(current_user)):
    auth = request.headers.get("authorization", "")
    token = auth.split(" ", 1)[1] if auth.startswith("Bearer ") else ""
    headers = {"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"}
    return StreamingResponse(_event_stream(user.id, token, body.message, body.confirm), media_type="text/event-stream", headers=headers)
