from fastapi import APIRouter, Depends, Request, Response

from core.security import current_user, limit_booking, require_access_key
from schemas.booking import BookingRequest, BookingResponse, QuoteRequest, QuoteResponse
from schemas.user import User
from services.booking_service import BookingService, OfferGoneError

router = APIRouter(
    prefix="/bookings",
    tags=["bookings"],
    dependencies=[Depends(require_access_key), Depends(limit_booking)],
)


def get_booking_service(request: Request) -> BookingService:
    return request.app.state.booking_service


def _with_status(response: Response, booking: BookingResponse) -> BookingResponse:
    if booking.status == "pending":
        response.status_code = 202
    return booking


@router.post(
    "/quote",
    response_model=QuoteResponse,
    summary="Check the current price and terms of a hotel offer before booking",
)
async def create_quote(
    body: QuoteRequest,
    request: Request,
    user: User = Depends(current_user),
    service: BookingService = Depends(get_booking_service),
) -> QuoteResponse:
    try:
        return await service.quote(body.offer_id, user.user_id)
    except OfferGoneError:
        request.app.state.chat_service.forget_offer(body.offer_id)
        raise


@router.post(
    "",
    response_model=BookingResponse,
    summary="Book a quote in test mode; repeating the call never books twice",
)
async def create_booking(
    body: BookingRequest,
    response: Response,
    user: User = Depends(current_user),
    service: BookingService = Depends(get_booking_service),
) -> BookingResponse:
    return _with_status(response, await service.book(body, user.user_id))


@router.get("", response_model=list[BookingResponse], summary="This traveller's bookings")
async def list_bookings(
    user: User = Depends(current_user),
    service: BookingService = Depends(get_booking_service),
) -> list[BookingResponse]:
    return await service.list(user.user_id)


@router.get("/{booking_id}", response_model=BookingResponse)
async def get_booking(
    booking_id: str,
    response: Response,
    user: User = Depends(current_user),
    service: BookingService = Depends(get_booking_service),
) -> BookingResponse:
    return _with_status(response, await service.get(booking_id, user.user_id))


@router.post("/{booking_id}/cancel", response_model=BookingResponse)
async def cancel_booking(
    booking_id: str,
    user: User = Depends(current_user),
    service: BookingService = Depends(get_booking_service),
) -> BookingResponse:
    return await service.cancel(booking_id, user.user_id)
