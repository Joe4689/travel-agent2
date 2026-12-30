from fastapi import APIRouter, Depends, Request, Response

from core.security import (
    end_browser_login,
    get_auth_service,
    keep_browser_login,
    limit_auth,
    login_token,
    require_access_key,
)
from schemas.user import LogInRequest, SessionResponse, SignUpRequest, User
from services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"], dependencies=[Depends(require_access_key)])


async def _log_in(user: User, request: Request, response: Response, auth: AuthService) -> SessionResponse:
    # a browser has one login at a time, always with a fresh token
    await auth.log_out(login_token(request))
    keep_browser_login(request, response, await auth.start_login(user))
    return SessionResponse(user=user)


@router.post(
    "/signup",
    response_model=SessionResponse,
    status_code=201,
    dependencies=[Depends(limit_auth)],
    summary="Create an account and log in",
)
async def sign_up(
    body: SignUpRequest, request: Request, response: Response, auth: AuthService = Depends(get_auth_service)
) -> SessionResponse:
    return await _log_in(await auth.sign_up(body), request, response, auth)


@router.post(
    "/login",
    response_model=SessionResponse,
    dependencies=[Depends(limit_auth)],
    summary="Log in with email and password",
)
async def log_in(
    body: LogInRequest, request: Request, response: Response, auth: AuthService = Depends(get_auth_service)
) -> SessionResponse:
    return await _log_in(await auth.check(body), request, response, auth)


@router.post("/logout", response_model=SessionResponse, summary="End this browser's login")
async def log_out(
    request: Request, response: Response, auth: AuthService = Depends(get_auth_service)
) -> SessionResponse:
    await auth.log_out(login_token(request))
    end_browser_login(request, response)
    return SessionResponse(user=None)


@router.get("/session", response_model=SessionResponse, summary="Who is logged in, or null")
async def session(request: Request, auth: AuthService = Depends(get_auth_service)) -> SessionResponse:
    return SessionResponse(user=await auth.user_for(login_token(request)))
