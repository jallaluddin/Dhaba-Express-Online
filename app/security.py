
"""Passwords, tokens and who is calling. (Milestone 4)

Docs: https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError
from pwdlib import PasswordHash
from sqlmodel import Session, select

from app.config import get_settings
from app.database import SessionDep, engine, init_db
from app.models import User

log = logging.getLogger(__name__)

# Password hashing and OAuth2 configuration.
password_hash = PasswordHash.recommended()
DUMMY_HASH = password_hash.hash("dummy-password-for-timing")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")

settings = get_settings()


def hash_password(password: str) -> str:
    """Hash a password using Argon2."""
    return password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    """Verify a password against its hash."""
    return password_hash.verify(password, hashed)


def authenticate(session: Session, username: str, password: str) -> User | None:
    """The user, or None. A wrong name and a wrong password must take the same time."""

    # Normalize the username.
    username = username.strip().lower()

    # Find the user.
    user = session.exec(
        select(User).where(User.username == username)
    ).first()

    # Perform a dummy verification if the user does not exist.
    if user is None:
        verify_password(password, DUMMY_HASH)
        return None

    # Verify the actual password.
    if not verify_password(password, user.password_hash):
        return None

    return user


def create_access_token(username: str, minutes: int | None = None) -> str:
    """A signed JWT with sub (username) and exp (expiration time)."""

    if minutes is None:
        minutes = settings.token_minutes

    expire = datetime.now(UTC) + timedelta(minutes=minutes)

    payload = {
        "sub": username,
        "exp": expire,
    }

    return jwt.encode(
        payload,
        settings.secret_key,
        algorithm=settings.algorithm,
    )


def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    session: SessionDep,
) -> User:
    """A dependency: the logged-in user, or 401."""

    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.algorithm],
        )
        username = payload.get("sub")

        if not username:
            raise credentials_exception

    except InvalidTokenError:
        raise credentials_exception

    user = session.exec(
        select(User).where(User.username == username)
    ).first()

    if user is None:
        raise credentials_exception

    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_staff(user: CurrentUser) -> User:
    """Allow staff members only."""

    if user.role != "staff":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Staff only",
        )

    return user


StaffUser = Annotated[User, Depends(require_staff)]


def ensure_staff_account(
    _: Annotated[None, Depends(init_db, scope="lifespan")],
) -> None:
    """Create the staff account from .env when the app starts."""

    with Session(engine) as session:
        user = session.exec(
            select(User).where(
                User.username == settings.staff_username
            )
        ).first()

        if user is None:
            staff = User(
                username=settings.staff_username,
                password_hash=hash_password(settings.staff_password),
                role="staff",
            )

            session.add(staff)
            session.commit()

            log.info(
                "Created staff account: %s",
                settings.staff_username,
            )
