
"""The database: one engine for the app, one session per request. (Milestone 1)

Docs: https://fastapi.tiangolo.com/tutorial/sql-databases/
"""

import logging
from pathlib import Path
from typing import Annotated

from fastapi import Depends
from sqlmodel import Session, SQLModel, create_engine, select

from app.config import get_settings
from app.models import MENU, Dish

log = logging.getLogger(__name__)

# One engine for the whole app.
# SQLite needs check_same_thread=False with FastAPI.
settings = get_settings()
connect_args = (
    {"check_same_thread": False}
    if settings.database_url.startswith("sqlite")
    else {}
)
engine = create_engine(settings.database_url, connect_args=connect_args)


def init_db() -> None:
    """Runs once when the app starts (a lifespan dependency in main.py)."""

    # Create the database folder if using SQLite.
    if settings.database_url.startswith("sqlite:///"):
        db_file = settings.database_url.removeprefix("sqlite:///")
        Path(db_file).parent.mkdir(parents=True, exist_ok=True)

    # Create all database tables.
    SQLModel.metadata.create_all(engine)

    # Add the menu only if no dishes exist.
    with Session(engine) as session:
        if session.exec(select(Dish)).first() is None:
            session.add_all(Dish(**row) for row in MENU)
            session.commit()

    log.info("Saved the menu: %s dishes", len(MENU))


def get_session():
    """A dependency with yield: one session per request, always closed afterwards."""

    with Session(engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]
