from pydantic import BaseModel


class AdminStatsResponse(BaseModel):
    total_users: int
    total_orders: int
    total_revenue: float
    today_revenue: float
    orders_by_status: dict[str, int]


class PopularDish(BaseModel):
    name: str
    quantity: int


class DailyOrders(BaseModel):
    day: str
    count: int


class ActivityResponse(BaseModel):
    active_customers_7d: int
    orders_7d: int
    daily_orders: list[DailyOrders]
    popular_dishes: list[PopularDish]
