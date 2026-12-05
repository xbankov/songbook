import logging

from app.schemas.auth import LoginRequest, Token
from app.services.auth import create_access_token, verify_credentials
from app.services.login_limiter import LoginRateLimiter
from fastapi import APIRouter, HTTPException, Request, status

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])

login_limiter = LoginRateLimiter()


def _client_address(request: Request) -> str:
    # uvicorn sets the client from X-Forwarded-For only when the request comes
    # from a trusted proxy (FORWARDED_ALLOW_IPS), so clients cannot fake it.
    # Without a known client all such requests share one counter.
    return request.client.host if request.client else "unknown"


@router.post("/login", response_model=Token)
async def login(body: LoginRequest, request: Request):
    client = _client_address(request)
    retry_after = login_limiter.retry_after(client)
    if retry_after is not None:
        logger.warning("Refused sign-in from %s: too many failed attempts", client)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                "Too many failed sign-in attempts. "
                f"Try again in {retry_after} seconds."
            ),
            headers={"Retry-After": str(retry_after)},
        )
    if not verify_credentials(body.username, body.password):
        login_limiter.record_failure(client)
        logger.info("Failed sign-in from %s", client)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials"
        )
    login_limiter.reset(client)
    return Token(
        access_token=create_access_token(),
        token_type="bearer",
    )
