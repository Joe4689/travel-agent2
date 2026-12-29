import asyncio
import time

from dotenv import load_dotenv


async def main():
    load_dotenv(".env")

    from core.config import get_settings
    from services.hotel_recommendations import hotel_details
    from services.hotel_reranker import rerank_hotels
    from services.llm_client import OllamaClient

    client = OllamaClient(get_settings())

    print("=" * 65)
    print("AI HOTEL RERANKER TEST")
    print("=" * 65)
    print("Model:", client.model)

    hotel_ids = [
        "lp6b2dc",
        "lp516fd",
        "lp2a26c",
        "lp43843",
        "lp1a870",
    ]

    print("\nFetching real hotel information...")

    details = {
        hotel_id: hotel_details(hotel_id)
        for hotel_id in hotel_ids
    }

    hotels = [
        {
            "hotel_id": hotel_id,
            "name": data.get("name", hotel_id),
        }
        for hotel_id, data in details.items()
    ]

    print("\nORIGINAL HOTEL ORDER")

    for index, hotel in enumerate(hotels, 1):
        print(f"{index}. {hotel['name']}")

    scenarios = [
        ["history"],
        ["shopping"],
        ["food"],
        ["nature"],
    ]

    for interests in scenarios:
        print("\n" + "=" * 65)
        print("TRAVELLER INTEREST:", interests[0].upper())
        print("=" * 65)

        start = time.perf_counter()

        result = await rerank_hotels(
            hotels=hotels,
            interests=interests,
            details_by_id=details,
            client=client,
            timeout=120,
        )

        elapsed = time.perf_counter() - start

        print("Status:", result.status)
        print(f"Reranking time: {elapsed:.2f} seconds")

        for index, (hotel, evidence) in enumerate(
            zip(result.hotels, result.evidence),
            1
        ):
            print(f"\n{index}. {hotel['name']}")

            if evidence:
                print(f"   Reason: {evidence}")
            else:
                print("   Reason: No supporting evidence selected")

    print("\n" + "=" * 65)
    print("AI HOTEL RERANKER TEST FINISHED")
    print("=" * 65)


if __name__ == "__main__":
    asyncio.run(main())