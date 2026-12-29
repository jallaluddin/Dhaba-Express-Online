
"""Register, log in, and who am I. (Milestone 4)

Docs: https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlmodel import select

from app.database import SessionDep
from app.errors import UsernameTaken
from app.models import User
from app.schemas import Token, UserCreate, UserPublic
from app.security import CurrentUser, authenticate, create_access_token, hash_password

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
def register(
    user_data: UserCreate,
    session: SessionDep,
) -> UserPublic:
    existing_user = session.exec(
        select(User).where(User.username == user_data.username)
    ).first()

    if existing_user is not None:
        raise UsernameTaken()

    user = User(
        username=user_data.username,
        password_hash=hash_password(user_data.password),
    )

    session.add(user)
    session.commit()
    session.refresh(user)

    return user


@router.post("/token", response_model=Token)
def login(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    session: SessionDep,
) -> Token:
    user = authenticate(
        session,
        form_data.username,
        form_data.password,
    )

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return Token(
        access_token=create_access_token(user.username),
    )


@router.get("/me", response_model=UserPublic)
def read_users_me(user: CurrentUser) -> UserPublic:
    return user
