from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from app.api.auth import current_user
from app.agent.loop import run

router = APIRouter(prefix="/api")

class ChatIn(BaseModel):
    message: str
    confirm: bool = False

@router.post("/chat")
async def chat(body: ChatIn, request: Request, user=Depends(current_user)):
    auth = request.headers.get("authorization", "")
    token = auth.split(" ", 1)[1] if auth.startswith("Bearer ") else ""
    reply = await run(user.id, token, body.message, body.confirm)
    return {"reply": reply}
