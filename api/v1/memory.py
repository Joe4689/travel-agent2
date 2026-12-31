from fastapi import APIRouter, Depends, Request

from core.exceptions import ApplicationError
from core.security import current_user, limit_memory, require_access_key
from schemas.memory import MemoryChange, MemoryResponse
from schemas.user import User
from services.memory import TravellerMemory

router = APIRouter(
    prefix="/memory",
    tags=["memory"],
    dependencies=[Depends(require_access_key), Depends(limit_memory)],
)


def get_memory(request: Request) -> TravellerMemory:
    memory = request.app.state.chat_service.memory
    if memory is None:
        raise ApplicationError("Saved preferences need DATABASE_URL to be set.", status_code=503)
    return memory


@router.get("", response_model=MemoryResponse, summary="What is remembered about the traveler")
async def show_memory(
    user: User = Depends(current_user), memory: TravellerMemory = Depends(get_memory)
) -> MemoryResponse:
    return MemoryResponse.of(await memory.recall(user.user_id))


@router.patch(
    "",
    response_model=MemoryResponse,
    summary="Edit what is remembered, or turn memory on again",
    description="Only the preferences that are sent change; null or [] removes one. After DELETE, "
    "nothing can be saved until `enabled: true` is sent.",
)
async def change_memory(
    body: MemoryChange,
    user: User = Depends(current_user),
    memory: TravellerMemory = Depends(get_memory),
) -> MemoryResponse:
    changes = body.preferences.model_dump(exclude_unset=True) if body.preferences else {}
    saved = await memory.change(user.user_id, changes, turn_on=body.enabled)
    if not saved.enabled:
        raise ApplicationError("Turn memory on before saving preferences.", status_code=409)
    return MemoryResponse.of(saved)


@router.delete("", status_code=204, summary="Forget the traveler, and stop remembering")
async def forget_memory(
    user: User = Depends(current_user), memory: TravellerMemory = Depends(get_memory)
) -> None:
    await memory.forget(user.user_id)
