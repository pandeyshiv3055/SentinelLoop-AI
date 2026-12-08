from typing import List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.config import get_settings

router = APIRouter(prefix="/api/copilot", tags=["copilot"])


class ChatIn(BaseModel):
    message: str
    history: Optional[List[dict]] = None


@router.post("/chat")
async def copilot_chat(body: ChatIn):
    if not get_settings().AI_ENABLED:
        raise HTTPException(status_code=503, detail="AI features are disabled (AI_ENABLED=false).")
    from backend.ai.copilot import chat

    return await chat(body.message, body.history)
