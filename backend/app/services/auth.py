import secrets
from datetime import datetime, timedelta, timezone

from app.config import settings
from jose import JWTError, jwt


def verify_credentials(username: str, password: str) -> bool:
    # Compare both fields in constant time and always evaluate both, so the
    # response time does not reveal which field or how many characters matched.
    username_ok = secrets.compare_digest(
        username.encode("utf-8"), settings.auth_username.encode("utf-8")
    )
    password_ok = secrets.compare_digest(
        password.encode("utf-8"), settings.auth_password.encode("utf-8")
    )
    return username_ok & password_ok


def create_access_token() -> str:
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=settings.access_token_expire_minutes
    )
    return jwt.encode(
        {"role": "admin", "exp": expire, "type": "access"},
        settings.secret_key,
        algorithm="HS256",
    )


def decode_token(token: str) -> dict | None:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
        return payload
    except JWTError:
        return None
