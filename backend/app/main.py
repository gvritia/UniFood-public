# точка входа FastAPI
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from app.db import engine, Base
from pathlib import Path
from app.routers import routers_user
from app.api.auth import router as api_router
from app.routers import routers_menu
from app.routers import routers_cart
from app.routers import routers_order
from app.routers import routers_profile  # Новый роутер профиля
from app.routers import routers_admin  # Роутер админки
from app.routers import routers_feedback
import logging
import json
import time
import os
import socket
from prometheus_client import start_http_server
from uuid import uuid4
from sqlalchemy import text
from starlette.middleware.base import BaseHTTPMiddleware
from app.services.monitoring import request_metrics, http_requests, http_duration

# Настройка логгера
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
if os.getenv("METRICS_ENABLED", "false").lower() == "true":
    # Separate internal port: metrics are never proxied by the public frontend.
    start_http_server(9000)

# Создаем все таблицы в базе данных
# В продакшене лучше использовать Alembic для миграций
Base.metadata.create_all(bind=engine)

# Создаем экземпляр FastAPI
app = FastAPI(
    title="UniFood API",
    description=(
        "REST API для меню, корзины и заказов UniFood. "
        "Защищённые методы принимают `Authorization: Bearer <JWT>`. "
        "Форма входа использует email в поле `username`. "
        "Подробные сценарии и примеры запросов находятся в `docs/api.md` репозитория."
    ),
    version="1.0",
    openapi_tags=[
        {"name": "auth", "description": "Вход и данные текущего пользователя"},
        {"name": "users", "description": "Регистрация и пользовательские записи"},
        {"name": "menu", "description": "Каталог блюд и управление меню"},
        {"name": "cart", "description": "Корзина текущего пользователя"},
        {"name": "orders", "description": "Оформление и история заказов"},
        {"name": "profile", "description": "Профиль и демонстрационный баланс"},
        {"name": "admin", "description": "Статистика и управление для администратора"},
    ],
)

# CORS для фронтенда (React)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000","http://localhost:5173","http://localhost:5174",
        "http://127.0.0.1:5173", "http://127.0.0.1:5174", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Ловим все необработанные исключения
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled error at {request.url}: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"detail": "Внутренняя ошибка сервера. Мы уже разбираемся."}
    )

# Ловим ошибки валидации (400 Bad Request)
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    # Не возвращаем и не записываем в лог значения полей, в том числе пароли.
    safe_errors = [
        {key: value for key, value in error.items() if key not in {"input", "ctx"}}
        for error in exc.errors()
    ]
    logger.warning("Validation error at %s: %s", request.url.path, safe_errors)
    return JSONResponse(
        status_code=422,
        content={"detail": safe_errors}
    )

class LoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = uuid4().hex
        started = time.monotonic()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("Unhandled request %s", request_id)
            response = JSONResponse(status_code=500, content={"detail": "Внутренняя ошибка сервера"})
        duration_ms = (time.monotonic() - started) * 1000
        request_metrics.record(response.status_code, duration_ms)
        route = request.scope.get("route")
        route_name = getattr(route, "path", "unmatched")
        http_requests.labels(request.method, route_name, str(response.status_code)).inc()
        http_duration.labels(request.method, route_name).observe(duration_ms / 1000)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Backend-Instance"] = socket.gethostname()
        logger.info(json.dumps({
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status": response.status_code,
            "duration_ms": round(duration_ms, 1),
        }, ensure_ascii=False))
        return response

# Добавляем middleware
app.add_middleware(LoggingMiddleware)
# Подключаем роутеры
app.include_router(routers_user.router)
app.include_router(api_router)
app.include_router(routers_menu.router)
app.include_router(routers_cart.router)
app.include_router(routers_order.router)
app.include_router(routers_profile.router)  # Подключаем роутер профиля
app.include_router(routers_admin.router)  # Подключаем роутер админки
app.include_router(routers_feedback.router)

# Раздача статики (фото блюд)
STATIC_DIR = Path(__file__).parent.parent / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

@app.get("/")
def root():
    return {"message": "Добро пожаловать в API управления пользователями"}

@app.get("/health")
def health_check():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:
        logger.error("Database health check failed: %s", exc)
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
    return {"status": "healthy", "database": "connected"}
