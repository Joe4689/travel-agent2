# Chat in the terminal like on the website, with live hotels and Long-Term Memory:
#   python -m scripts.chat
#   python -m scripts.chat "7 days in Italy" "two people"
# Every start is a new chat of the same traveller, so what it remembers can be tried out.

import asyncio
import sys
import uuid
import warnings

# noisy deprecation warning from inside langgraph
warnings.filterwarnings("ignore", message=".*allowed_objects.*")

from core.config import get_settings
from schemas.chat import ChatRequest
from services.chat_service import ChatService, build_chat_service
from services.sqlite_memory import open_memory_store

TRAVELLER = "terminal"  # no account has this ID; those are UUIDs


async def main(messages: list[str]) -> None:
    settings = get_settings()
    if not settings.database_url:
        await chat(build_chat_service(settings), messages)
        return
    async with open_memory_store(settings.database_url) as memory:
        await chat(build_chat_service(settings, memory=memory), messages)


async def chat(service: ChatService, messages: list[str]) -> None:
    session = f"terminal_{uuid.uuid4().hex[:8]}"

    async def send(text: str) -> None:
        answer = await service.handle(ChatRequest(session_id=session, message=text), user_id=TRAVELLER)
        print(f"bot: {answer.reply}")
        for hotel in answer.hotels:
            print(f"     - {hotel.name}, {hotel.stars} stars, {hotel.stay_total} {hotel.currency}")
        print(f"     [{answer.status}]\n")

    if messages:
        for text in messages:
            print(f"you: {text}")
            await send(text)
        return

    print("Type a message and press Enter (empty line or Ctrl+C to stop).\n")
    while text := input("you: ").strip():
        await send(text)


if __name__ == "__main__":
    try:
        asyncio.run(main(sys.argv[1:]))
    except (KeyboardInterrupt, EOFError):
        print("\nChat stopped.")
