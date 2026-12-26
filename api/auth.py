import hashlib
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
import jwt
import bcrypt

logger = logging.getLogger("aegis.auth")

_IS_PRODUCTION = os.getenv("AEGIS_ENV", "development").lower() == "production"

_env_secret = os.getenv("SECRET_KEY")
if _env_secret:
    SECRET_KEY = _env_secret
elif _IS_PRODUCTION:
    raise RuntimeError("SECRET_KEY environment variable must be set when AEGIS_ENV=production.")
else:
    SECRET_KEY = secrets.token_urlsafe(32)
    logger.warning("SECRET_KEY is not set; generated an ephemeral key for this session.")

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")

_admin_user = os.getenv("AEGIS_ADMIN_USER", "admin")
_admin_password = os.getenv("AEGIS_ADMIN_PASSWORD")
if not _admin_password:
    if _IS_PRODUCTION:
        raise RuntimeError("AEGIS_ADMIN_PASSWORD must be set when AEGIS_ENV=production.")
    _admin_password = secrets.token_urlsafe(12)
    # printed on purpose: it is the only way to read it, and it lasts until the process ends
    logger.warning("AEGIS_ADMIN_PASSWORD is not set; generated one for this run: %s", _admin_password)


def _digest(password: str) -> bytes:
    """bcrypt takes 72 bytes at most and raises beyond that; a hex digest of any password fits."""
    return hashlib.sha256(password.encode("utf-8", "surrogatepass")).hexdigest().encode()


def _hash_password(password: str) -> bytes:
    return bcrypt.hashpw(_digest(password), bcrypt.gensalt())


def _verify_password(plain_password: str, hashed_password: bytes) -> bool:
    return bcrypt.checkpw(_digest(plain_password), hashed_password)


FAKE_USERS_DB = {
    _admin_user: {
        "username": _admin_user,
        "password_hash": _hash_password(_admin_password),
    }
}


# checked for an unknown username, so that it takes as long as a wrong password
_UNKNOWN_USER_HASH = _hash_password(secrets.token_urlsafe(16))


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(minutes=15))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def authenticate_user(username: str, password: str):
    user = FAKE_USERS_DB.get(username)
    matches = _verify_password(password, user["password_hash"] if user else _UNKNOWN_USER_HASH)
    return user if user and matches else False


def token_expiry(token: str) -> float:
    """When an already verified token stops being valid (epoch seconds)."""
    return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])["exp"]


def verify_token(token: Optional[str]) -> Optional[dict]:
    """Decode and validate a JWT token, returning the user dict or None."""
    if not token:
        return None
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: Optional[str] = payload.get("sub")
        if username is None:
            return None
    except jwt.PyJWTError:
        return None
    return FAKE_USERS_DB.get(username)


async def get_current_user(token: str = Depends(oauth2_scheme)):
    user = verify_token(token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user
