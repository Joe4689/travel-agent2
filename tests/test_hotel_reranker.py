import asyncio
import json

from copy import deepcopy
from decimal import Decimal
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from services.hotel_reranker import hotel_facts, rerank_hotels


class TestHotelReranker(IsolatedAsyncioTestCase):

    def setUp(self):
        self.hotels = [
            {
                "hotel_id": "a",
                "offer_id": "private-a",
                "stay_total": Decimal("100.50"),
                "currency": "EGP",
            },
            {
                "hotel_id": "b",
                "offer_id": "private-b",
                "stay_total": Decimal("110.25"),
                "currency": "EGP",
            },
        ]

        self.details = {
            "a": {
                "hotelFacilities": ["Restaurant"]
            },
            "b": {
                "description": "Near the museum."
            },
        }

        self.client = AsyncMock()

    async def rank(self, pairs):
        self.client.chat_structured.return_value = json.dumps({
            "order": [
                {
                    "candidate": i,
                    "fact": f
                }
                for i, f in pairs
            ]
        })

        return await rerank_hotels(
            self.hotels,
            ["history"],
            self.details,
            self.client
        )

    def check_original(self, result, status):
        self.assertEqual(result.status, status)
        self.assertEqual(result.hotels, self.hotels)

        self.assertEqual(
            result.evidence,
            [None] * len(self.hotels)
        )

    async def test_preserves_prices_offers_and_cache(self):
        before = deepcopy(self.hotels)

        result = await self.rank([
            (1, 0),
            (0, None)
        ])

        self.assertEqual(result.status, "reranked")
        self.assertEqual(result.hotels, before[::-1])

        self.assertEqual(
            result.evidence,
            ["Near the museum.", None]
        )

        self.assertEqual(self.hotels, before)

        self.assertNotIn(
            "private-",
            str(self.client.chat_structured.call_args)
        )

    async def test_schema_with_missing_metadata(self):
        self.hotels.insert(
            1,
            {"hotel_id": "unknown"}
        )

        result = await self.rank([
            (2, 0),
            (0, None)
        ])

        messages, schema = (
            self.client.chat_structured.call_args.args
        )

        order = schema["properties"]["order"]

        self.assertEqual(
            (order["minItems"], order["maxItems"]),
            (2, 2)
        )

        ids = (
            schema["$defs"]["Pick"]
            ["properties"]["candidate"]["enum"]
        )

        self.assertEqual(ids, [0, 2])

        self.assertEqual(
            json.loads(
                messages[1]["content"]
            )["required_candidate_ids"],
            ids
        )

        self.assertEqual(
            result.hotels,
            self.hotels[::-1]
        )

    async def test_missing_candidate(self):
        self.check_original(
            await self.rank([(1, 0)]),
            "invalid_order"
        )

    async def test_duplicate_candidate(self):
        self.check_original(
            await self.rank([
                (1, 0),
                (1, 0)
            ]),
            "invalid_order"
        )

    async def test_invented_candidate(self):
        self.check_original(
            await self.rank([
                (2, 0),
                (0, None)
            ]),
            "invalid_order"
        )

    async def test_invented_fact(self):
        self.check_original(
            await self.rank([
                (1, 9),
                (0, None)
            ]),
            "invalid_fact"
        )

    async def test_no_match(self):
        self.check_original(
            await self.rank([
                (1, None),
                (0, None)
            ]),
            "no_match"
        )

    async def test_no_interests(self):
        result = await rerank_hotels(
            self.hotels,
            [],
            self.details,
            self.client
        )

        self.check_original(result, "skipped")

        self.client.chat_structured.assert_not_called()

    async def test_single_hotel(self):
        self.hotels.pop()

        self.check_original(
            await self.rank([]),
            "skipped"
        )

        self.client.chat_structured.assert_not_called()

    async def test_insufficient_details(self):
        self.details.pop("a")

        self.check_original(
            await self.rank([]),
            "insufficient_details"
        )

        self.client.chat_structured.assert_not_called()

    async def test_invalid_json(self):
        self.client.chat_structured.return_value = (
            "broken JSON"
        )

        result = await rerank_hotels(
            self.hotels,
            ["food"],
            self.details,
            self.client
        )

        self.check_original(result, "fallback")

    async def test_model_offline(self):
        self.client.chat_structured.side_effect = (
            RuntimeError("offline")
        )

        self.check_original(
            await self.rank([]),
            "fallback"
        )

    async def test_timeout(self):

        async def slow(*args, **kwargs):
            await asyncio.sleep(10)

        self.client.chat_structured.side_effect = slow

        result = await rerank_hotels(
            self.hotels,
            ["food"],
            self.details,
            self.client,
            timeout=0.01
        )

        self.check_original(result, "timeout")

    async def test_only_first_ten_offers_are_ranked(self):
        self.hotels = [
            {"hotel_id": str(i)}
            for i in range(12)
        ]

        self.details = {
            str(i): self.details["b"]
            for i in range(12)
        }

        result = await self.rank([
            (i, 0)
            for i in reversed(range(10))
        ])

        self.assertEqual(
            result.hotels,
            self.hotels[:10][::-1] + self.hotels[10:]
        )

        self.assertEqual(
            result.evidence[10:],
            [None, None]
        )

    def test_cairo_interest_priority(self):
        details = {
            "poi": [
                {
                    "name": "Museum",
                    "distanceKm": "0.4"
                },
                {
                    "name": "Bazaar",
                    "distanceKm": 2.8
                },
                {
                    "name": "Invalid",
                    "distanceKm": -1
                },
            ]
        }

        self.assertEqual(
            hotel_facts(details, ["history"])[0],
            "Museum — 0.4 km"
        )

        self.assertEqual(
            hotel_facts(details, ["shopping"])[0],
            "Bazaar — 2.8 km"
        )

        self.assertEqual(
            len(hotel_facts(details)),
            2
        )