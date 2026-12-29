
"""Place, list, read, cancel and watch orders. (Milestones 5 and 7)

Docs: https://fastapi.tiangolo.com/tutorial/body/
      https://fastapi.tiangolo.com/tutorial/dependencies/sub-dependencies/
      https://fastapi.tiangolo.com/tutorial/server-sent-events/
"""

import asyncio
import time
from collections.abc import AsyncIterable
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy import update
from sqlmodel import Session, col, select

from app.config import get_settings
from app.database import SessionDep, engine
from app.errors import BadOrder, CannotCancel, OrderNotFound
from app.models import Dish, Order, OrderItem
from app.schemas import FINAL_STATUSES, OrderCreate, OrderPublic, OrderStatus, StatusEvent
from app.security import CurrentUser

router = APIRouter(prefix="/orders", tags=["orders"])


def get_owned_order(
    order_id: Annotated[int, Path(ge=1)],
    user: CurrentUser,
    session: SessionDep,
) -> Order:
    """Return the order if the user owns it or is staff."""
    order = session.get(Order, order_id)

    if order is None or (
        order.user_id != user.id and user.role != "staff"
    ):
        raise OrderNotFound()

    return order


OwnedOrder = Annotated[Order, Depends(get_owned_order)]


@router.post("", response_model=OrderPublic, status_code=status.HTTP_201_CREATED)
def create_order(
    order_data: OrderCreate,
    user: CurrentUser,
    session: SessionDep,
) -> OrderPublic:
    # Load all requested dishes using ONE database query.
    dish_ids = [item.dish_id for item in order_data.items]

    dishes = session.exec(
        select(Dish).where(col(Dish.id).in_(dish_ids))
    ).all()

    dishes_by_id = {dish.id: dish for dish in dishes}

    # Create the order.
    order = Order(
        user_id=user.id,
        address=order_data.address,
        note=order_data.note,
    )

    # Add each requested dish using its database price.
    for item in order_data.items:
        dish = dishes_by_id.get(item.dish_id)

        if dish is None:
            raise BadOrder(f"We do not sell dish {item.dish_id}")

        if not dish.available:
            raise BadOrder(f"{dish.name} is sold out today")

        unit_price = dish.price
        line_total = unit_price * item.quantity

        order.items.append(
            OrderItem(
                dish_id=dish.id,
                dish_name=dish.name,
                quantity=item.quantity,
                unit_price=unit_price,
                line_total=line_total,
            )
        )

    # Calculate the total using our database prices.
    order.total = sum(item.line_total for item in order.items)

    session.add(order)
    session.commit()
    session.refresh(order)

    return OrderPublic.model_validate(order)


@router.get("", response_model=list[OrderPublic])
def list_orders(
    user: CurrentUser,
    session: SessionDep,
    status: OrderStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[OrderPublic]:
    query = select(Order).where(Order.user_id == user.id)

    if status is not None:
        query = query.where(Order.status == status)

    orders = session.exec(
        query
        .order_by(col(Order.created_at).desc())
        .offset(offset)
        .limit(limit)
    ).all()

    return [OrderPublic.model_validate(order) for order in orders]


@router.get("/{order_id}", response_model=OrderPublic)
def read_order(order: OwnedOrder) -> OrderPublic:
    return OrderPublic.model_validate(order)


@router.post("/{order_id}/cancel", response_model=OrderPublic)
def cancel_order(
    order: OwnedOrder,
    session: SessionDep,
) -> OrderPublic:
    # Change status only if the order is still placed.
    result = session.execute(
        update(Order)
        .where(
            Order.id == order.id,
            Order.status == "placed",
        )
        .values(status="cancelled")
    )

    session.commit()

    if result.rowcount != 1:
        raise CannotCancel()

    session.refresh(order)

    return OrderPublic.model_validate(order)


def current_status(order_id: int) -> StatusEvent:
    """READY. A NEW session each time, so we always read the latest status."""
    with Session(engine) as session:
        order = session.get(Order, order_id)
        return StatusEvent(order_id=order.id, status=order.status, delivery_minutes=order.delivery_minutes)


# TODO Milestone 7: GET /orders/{order_id}/events
# Live status with Server-Sent Events.

@router.get("/{order_id}/events", response_class=EventSourceResponse)
async def order_events(
    order: OwnedOrder,
) -> AsyncIterable[ServerSentEvent]:
    """Stream order status changes until the order reaches a final status."""
    settings = get_settings()
    deadline = time.monotonic() + settings.events_max_seconds
    last_event = None

    while time.monotonic() < deadline:
        event = current_status(order.id)

        # Send the initial status and every subsequent change.
        if event != last_event:
            yield ServerSentEvent(data=event, event="status")
            last_event = event

        # Stop when the order is finished.
        if event.status in FINAL_STATUSES:
            return

        await asyncio.sleep(settings.poll_seconds)
