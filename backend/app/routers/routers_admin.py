from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.orm import Session
from typing import List, Optional
import io
from datetime import date, datetime, timedelta, timezone

from ..db import get_db
from ..dependencies import get_current_admin
from ..schemas.schemas_user import UserResponse
from ..schemas.schemas_order import OrderResponse, OrderStatusUpdate, OrderStatus
from ..schemas.schemas_admin import AdminStatsResponse, ActivityResponse
from ..crud.crud_order import ORDER_RESPONSE_OPTIONS, update_order_status
from ..models.models_order import Order, OrderItem, OrderStatus
from ..models.models_menu import Menu
from ..services.monitoring import request_metrics
from ..models.models_user import User
from sqlalchemy import func, desc, asc

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/monitoring")
def get_monitoring(current_admin: UserResponse = Depends(get_current_admin)):
    return request_metrics.snapshot()


@router.get("/activity", response_model=ActivityResponse)
def get_activity(
    db: Session = Depends(get_db),
    current_admin: UserResponse = Depends(get_current_admin),
):
    """Aggregated activity from orders; no browsing history or client tracking."""
    start = datetime.now(timezone.utc) - timedelta(days=7)
    recent_orders = db.query(Order).filter(Order.created_at >= start)
    active_customers = db.query(func.count(func.distinct(Order.user_id))).filter(
        Order.created_at >= start, Order.user_id.is_not(None)
    ).scalar() or 0
    daily_rows = db.query(func.date(Order.created_at), func.count(Order.id)).filter(
        Order.created_at >= start
    ).group_by(func.date(Order.created_at)).order_by(func.date(Order.created_at)).all()
    popular_rows = db.query(Menu.food_name, func.sum(OrderItem.quantity)).join(
        OrderItem, OrderItem.menu_item_id == Menu.id
    ).join(Order, Order.id == OrderItem.order_id).filter(
        Order.created_at >= start, Order.status != OrderStatus.CANCELLED
    ).group_by(Menu.id, Menu.food_name).order_by(func.sum(OrderItem.quantity).desc()).limit(5).all()
    return {
        "active_customers_7d": active_customers,
        "orders_7d": recent_orders.count(),
        "daily_orders": [{"day": str(day), "count": count} for day, count in daily_rows],
        "popular_dishes": [{"name": name, "quantity": quantity} for name, quantity in popular_rows],
    }


# ====================== СТАТИСТИКА ======================
@router.get("/stats", response_model=AdminStatsResponse)
def get_admin_stats(
    db: Session = Depends(get_db),
    current_admin: UserResponse = Depends(get_current_admin),
):
    """Общая статистика для админ-панели (красиво для защиты курсовой)"""
    total_users = db.query(func.count(User.id)).scalar()
    total_orders = db.query(func.count(Order.id)).scalar()
    total_revenue = db.query(func.sum(Order.total_price)).filter(
        Order.status != OrderStatus.CANCELLED
    ).scalar() or 0.0

    # Выручка за сегодня
    today = date.today()
    today_revenue = db.query(func.sum(Order.total_price)).filter(
        func.date(Order.created_at) == today,
        Order.status != OrderStatus.CANCELLED,
    ).scalar() or 0.0

    # Количество заказов по статусам
    status_counts = db.query(
        Order.status,
        func.count(Order.id).label("count")
    ).group_by(Order.status).all()

    return {
        "total_users": total_users,
        "total_orders": total_orders,
        "total_revenue": round(float(total_revenue), 2),
        "today_revenue": round(float(today_revenue), 2),
        "orders_by_status": {status.value: count for status, count in status_counts}
    }


# ====================== ЗАКАЗЫ ======================
@router.get("/orders", response_model=List[OrderResponse])
def get_all_orders(
    db: Session = Depends(get_db),
    current_admin: UserResponse = Depends(get_current_admin),
    skip: int = 0,
    limit: int = 100,
    sort_by: str = Query("created_at", description="created_at | total_price | status | order_number"),
    order: str = Query("desc", description="asc | desc"),
    status_filter: Optional[OrderStatus] = None,
    search: Optional[str] = Query(None, description="Поиск по номеру заказа или email пользователя"),
):
    """Просмотр всех заказов + поиск + сортировка"""
    query = db.query(Order).options(*ORDER_RESPONSE_OPTIONS)

    if status_filter:
        query = query.filter(Order.status == status_filter)

    if search:
        query = query.filter(
            Order.order_number.ilike(f"%{search}%")
        )

    # Сортировка
    if sort_by == "total_price":
        query = query.order_by(Order.total_price.desc() if order == "desc" else Order.total_price.asc())
    elif sort_by == "status":
        query = query.order_by(Order.status.desc() if order == "desc" else Order.status.asc())
    elif sort_by == "order_number":
        query = query.order_by(Order.order_number.desc() if order == "desc" else Order.order_number.asc())
    else:
        query = query.order_by(Order.created_at.desc() if order == "desc" else Order.created_at.asc())

    return query.offset(skip).limit(limit).all()


@router.patch("/orders/{order_id}/status", response_model=OrderResponse)
def admin_change_order_status(
    order_id: int,
    status_update: OrderStatusUpdate,
    db: Session = Depends(get_db),
    current_admin: UserResponse = Depends(get_current_admin),
):
    """Админ меняет статус любого заказа"""
    try:
        updated = update_order_status(db, order_id, status_update.status)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not updated:
        raise HTTPException(status_code=404, detail="Заказ не найден")
    return updated


@router.get("/orders/{order_id}/download")
def download_order(
    order_id: int,
    format: str = Query("json", description="json или txt"),
    db: Session = Depends(get_db),
    current_admin: UserResponse = Depends(get_current_admin),
):
    """Скачать заказ в JSON или в виде чека TXT"""
    order = db.query(Order).options(*ORDER_RESPONSE_OPTIONS).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Заказ не найден")

    if format == "json":
        return JSONResponse(
            content={
                "order_number": order.order_number,
                "created_at": order.created_at.isoformat(),
                "total_price": order.total_price,
                "status": order.status.value,
                "items": [
                    {
                        "name": item.menu_item.food_name if item.menu_item else "Товар удалён",
                        "quantity": item.quantity,
                        "price": item.price_at_order,
                        "subtotal": round(item.quantity * item.price_at_order, 2)
                    } for item in order.items
                ]
            },
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="order_{order.order_number}.json"'}
        )

    # TXT-чек
    txt_content = f"""ЧЕК № {order.order_number}
Дата: {order.created_at.strftime('%d.%m.%Y %H:%M')}
Статус: {order.status.value.upper()}

ПОЗИЦИИ:
"""
    for item in order.items:
        name = item.menu_item.food_name if item.menu_item else "Товар удалён"
        txt_content += f"{name} ×{item.quantity} = {item.quantity * item.price_at_order:.2f} ₽\n"

    txt_content += f"\nИТОГО: {order.total_price:.2f} ₽\n"
    txt_content += "Спасибо за заказ в UniFood! 👋\n"

    return StreamingResponse(
        io.StringIO(txt_content),
        media_type="text/plain",
        headers={"Content-Disposition": f'attachment; filename="check_{order.order_number}.txt"'}
    )


# ====================== ПОЛЬЗОВАТЕЛИ ======================
@router.get("/users", response_model=List[UserResponse])
def get_all_users(
    db: Session = Depends(get_db),
    current_admin: UserResponse = Depends(get_current_admin),
    skip: int = 0,
    limit: int = 100,
    sort_by: str = Query("created_at", description="created_at | name | email | balance"),
    order: str = Query("desc", description="asc | desc"),
    search: Optional[str] = Query(None, description="Поиск по имени или email"),
):
    """Просмотр всех пользователей + поиск + сортировка"""
    query = db.query(User)

    if search:
        query = query.filter(
            (User.name.ilike(f"%{search}%")) | (User.email.ilike(f"%{search}%"))
        )

    sort_column = {
        "name": User.name,
        "email": User.email,
        "balance": User.balance,
        "created_at": User.created_at,
    }.get(sort_by, User.created_at)

    direction = desc if order == "desc" else asc
    query = query.order_by(direction(sort_column))

    return query.offset(skip).limit(limit).all()
