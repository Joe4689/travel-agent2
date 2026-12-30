from fastapi import APIRouter, Depends, Request

from core.security import current_user, limit_chat, require_access_key
from schemas.chat import ChatRequest, ChatResponse
from schemas.user import User
from services.chat_service import ChatService

router = APIRouter(
    tags=["chat"], dependencies=[Depends(require_access_key), Depends(limit_chat)]
)


def get_chat_service(request: Request) -> ChatService:
    return request.app.state.chat_service


@router.post("/chat", response_model=ChatResponse)
async def chat(
    body: ChatRequest,
    user: User = Depends(current_user),
    service: ChatService = Depends(get_chat_service),
) -> ChatResponse:
    return await service.handle(body, user_id=user.user_id)
