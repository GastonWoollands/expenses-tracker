"""
Chatbot API router for expense queries.
"""

import asyncio
import logging
from collections import defaultdict

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any

from agent.service import FAILED, expense_agent
from models.user import User
from auth.firebase_auth import get_current_user
from database.neon_client import get_neon
from database.transaction import open_transaction

logger = logging.getLogger(__name__)

# Each answer holds a database connection while the model thinks. The rest wait here without one.
MAX_CHATS = 4
chats = asyncio.Semaphore(MAX_CHATS)
chat_of: Dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

router = APIRouter(prefix="/api/v1/chatbot", tags=["chatbot"])


class ChatMessage(BaseModel):
    """Chat message model."""
    user: str
    bot: str


class QueryRequest(BaseModel):
    """Request model for chatbot query."""
    question: str = Field(..., min_length=1, max_length=500)
    history: Optional[List[ChatMessage]] = None


class QueryResponse(BaseModel):
    """Response model for chatbot query."""
    answer: str
    intent: str
    should_log_expense: bool = False
    data: Optional[List[Dict[str, Any]]] = None
    error: Optional[str] = None


@router.post("/query", response_model=QueryResponse)
async def query_expenses(
    request: QueryRequest,
    current_user: User = Depends(get_current_user),
):
    """
    Answer a question about the user's expenses. This chat cannot change them.

    `history` is accepted but not used: the conversation is remembered on the server.
    """
    
    try:
        async with chat_of[current_user.uid], chats, open_transaction(get_neon()) as db:
            answer = await expense_agent.reply(db, current_user.uid, request.question, can_write=False)
    except Exception as e:
        logger.error("Chat failed: %s", type(e).__name__)
        answer = FAILED
    return QueryResponse(answer=answer, intent="query")
