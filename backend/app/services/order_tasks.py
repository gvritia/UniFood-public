import asyncio
from app.models.models_order import Order, OrderStatus
from app.db import SessionLocal


async def change_order_status_after_delay(order_id: int, delay_seconds: int = 45):
    """Автоматически меняет статус заказа: NEW → PREPARING → READY"""
    await asyncio.sleep(delay_seconds)

    with SessionLocal() as db:
        changed = db.query(Order).filter(Order.id == order_id, Order.status == OrderStatus.NEW).update(
            {Order.status: OrderStatus.PREPARING}, synchronize_session=False
        )
        db.commit()
        if not changed:
            return

    await asyncio.sleep(35)
    with SessionLocal() as db:
        try:
            db.query(Order).filter(Order.id == order_id, Order.status == OrderStatus.PREPARING).update(
                {Order.status: OrderStatus.READY}, synchronize_session=False
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
