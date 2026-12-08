"""HTTP checks for role and resource ownership rules on an isolated database."""

import os
import logging
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ["DATABASE_URL"] = "postgresql+psycopg2://test:test@localhost/test"
os.environ["SECRET_KEY"] = "test-only-signing-key-long-enough"

from app.db import Base, get_db  # noqa: E402

with patch.object(Base.metadata, "create_all"):
    from app.main import app  # noqa: E402

from app.api.auth import create_access_token  # noqa: E402
from app.create_sample_data import DEMO_ACCOUNTS, DEMO_PASSWORD, seed_demo_data  # noqa: E402
from app.crud.crud_user import user as crud_user  # noqa: E402
from app.models.models_cart import CartItem  # noqa: E402
from app.models.models_menu import Menu  # noqa: E402
from app.models.models_order import Order, OrderItem, OrderStatus  # noqa: E402
from app.models.models_user import User  # noqa: E402
from app.models.models_feedback import Feedback  # noqa: E402
from app.routers import routers_menu  # noqa: E402
from app.services.menu_cache import MenuCache, menu_cache  # noqa: E402

logging.getLogger("app.main").setLevel(logging.ERROR)
logging.getLogger("httpx").setLevel(logging.ERROR)


class AuthorizationTests(unittest.TestCase):
    def setUp(self):
        menu_cache.invalidate()
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine)

        def test_db():
            with self.sessions() as db:
                yield db

        app.dependency_overrides[get_db] = test_db
        self.client = TestClient(app)
        self.db = self.sessions()
        self.admin = User(email="admin@example.com", name="Admin", hashed_password="unused", is_admin=True)
        self.alice = User(email="alice@example.com", name="Alice", hashed_password="unused", is_admin=False)
        self.bob = User(email="bob@example.com", name="Bob", hashed_password="unused", is_admin=False)
        self.db.add_all([self.admin, self.alice, self.bob])
        self.db.commit()

    def tearDown(self):
        menu_cache.invalidate()
        self.db.close()
        self.client.close()
        app.dependency_overrides.clear()
        self.engine.dispose()

    @staticmethod
    def auth(user):
        return {"Authorization": f"Bearer {create_access_token({'sub': user.email})}"}

    def test_registration_cannot_assign_admin_role(self):
        data = {"email": "new@example.com", "name": "New", "password": "StrongPass1!"}
        denied = self.client.post("/users/", json={**data, "is_admin": True})
        self.assertEqual(denied.status_code, 422)

        created = self.client.post("/users/", json=data)
        self.assertEqual(created.status_code, 201)
        self.assertFalse(created.json()["is_admin"])

        login = self.client.post(
            "/auth/login",
            data={"username": data["email"], "password": data["password"]},
        )
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.json()["user"]["id"], created.json()["id"])
        token = login.json()["access_token"]
        self.assertEqual(
            self.client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.get("/auth/me", headers={"Authorization": "Bearer invalid"}).status_code,
            401,
        )

    def test_feedback_validation_ownership_and_admin_summary(self):
        self.assertEqual(self.client.post("/feedback/", json={"rating": 5, "comment": "Хорошо"}).status_code, 401)
        headers = self.auth(self.alice)
        for payload in ({"rating": 6, "comment": "Хорошо"}, {"rating": 3, "comment": "   "}):
            self.assertEqual(self.client.post("/feedback/", json=payload, headers=headers).status_code, 422)
        created = self.client.post("/feedback/", json={"rating": 5, "comment": "  Вкусный обед  "}, headers=headers)
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["comment"], "Вкусный обед")
        self.assertEqual(len(self.client.get("/feedback/me", headers=headers).json()), 1)
        self.assertEqual(self.client.get("/feedback/me", headers=self.auth(self.bob)).json(), [])
        self.assertEqual(self.client.get("/feedback/summary", headers=headers).status_code, 403)
        summary = self.client.get("/feedback/summary", headers=self.auth(self.admin))
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(summary.json()["count"], 1)
        self.assertEqual(summary.json()["average_rating"], 5)
        self.assertEqual(self.db.query(Feedback).count(), 1)

    def test_activity_and_monitoring_require_admin(self):
        for path in ("/admin/activity", "/admin/monitoring"):
            self.assertEqual(self.client.get(path).status_code, 401)
            self.assertEqual(self.client.get(path, headers=self.auth(self.alice)).status_code, 403)
            self.assertEqual(self.client.get(path, headers=self.auth(self.admin)).status_code, 200)

        dish = Menu(food_name="Analytics meal", price=90, category="Test")
        self.db.add(dish)
        self.db.flush()
        self.db.add_all([
            Order(user_id=self.alice.id, total_price=180, status=OrderStatus.COMPLETED,
                  order_number="ANALYTICS-1", items=[OrderItem(menu_item_id=dish.id, quantity=2, price_at_order=90)]),
            Order(user_id=self.alice.id, total_price=90, status=OrderStatus.CANCELLED,
                  order_number="ANALYTICS-2", items=[OrderItem(menu_item_id=dish.id, quantity=1, price_at_order=90)]),
        ])
        self.db.commit()
        activity = self.client.get("/admin/activity", headers=self.auth(self.admin)).json()
        self.assertEqual(activity["active_customers_7d"], 1)
        self.assertEqual(activity["orders_7d"], 2)
        self.assertEqual(activity["popular_dishes"], [{"name": "Analytics meal", "quantity": 2}])
        stats = self.client.get("/admin/stats", headers=self.auth(self.admin)).json()
        self.assertEqual(stats["total_revenue"], 180)

    def test_user_management_requires_admin(self):
        path = f"/users/{self.bob.id}"
        self.assertEqual(self.client.get("/users/").status_code, 401)
        self.assertEqual(self.client.get("/users/", headers=self.auth(self.alice)).status_code, 403)
        self.assertEqual(self.client.get(path, headers=self.auth(self.alice)).status_code, 403)
        self.assertEqual(self.client.put(path, json={"is_admin": True}, headers=self.auth(self.alice)).status_code, 403)
        self.assertEqual(self.client.delete(path, headers=self.auth(self.alice)).status_code, 403)
        self.assertEqual(self.client.get("/users/", headers=self.auth(self.admin)).status_code, 200)
        self.assertEqual(self.client.put(path, json={"is_admin": True}, headers=self.auth(self.admin)).status_code, 200)

    def test_profile_cannot_change_role(self):
        headers = self.auth(self.alice)
        self.assertEqual(
            self.client.put("/profile/me", json={"is_admin": True}, headers=headers).status_code,
            422,
        )
        response = self.client.get("/profile/me", headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["is_admin"])
        self.assertEqual(
            self.client.put("/profile/me", json={"name": "Alice Updated"}, headers=headers).status_code,
            200,
        )

    def test_cart_item_belongs_to_current_user(self):
        menu = Menu(food_name="Test meal", price=100, category="Test")
        self.db.add(menu)
        self.db.flush()
        item = CartItem(user_id=self.bob.id, menu_item_id=menu.id, quantity=1)
        self.db.add(item)
        self.db.commit()

        item_id = item.id
        path = f"/cart/{item_id}"
        self.assertEqual(self.client.delete(path, headers=self.auth(self.alice)).status_code, 404)
        self.assertEqual(
            self.client.patch(path, json={"quantity": 2}, headers=self.auth(self.alice)).status_code,
            404,
        )
        self.assertIsNotNone(self.db.get(CartItem, item_id))
        self.assertEqual(self.client.delete(path, headers=self.auth(self.bob)).status_code, 204)
        self.db.expire_all()
        self.assertIsNone(self.db.get(CartItem, item_id))

        second_item = CartItem(user_id=self.bob.id, menu_item_id=menu.id, quantity=1)
        self.db.add(second_item)
        self.db.commit()
        second_id = second_item.id
        self.assertEqual(
            self.client.patch(
                f"/cart/{second_id}", json={"quantity": 0}, headers=self.auth(self.bob)
            ).status_code,
            204,
        )
        self.db.expire_all()
        self.assertIsNone(self.db.get(CartItem, second_id))

    def test_only_admin_sets_working_order_status(self):
        order = Order(user_id=self.alice.id, total_price=100, status=OrderStatus.NEW, order_number="TEST-1")
        self.db.add(order)
        self.db.commit()
        path = f"/orders/{order.id}/status"
        self.assertEqual(
            self.client.patch(path, json={"status": "ready"}, headers=self.auth(self.alice)).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(path, json={"status": "cancelled"}, headers=self.auth(self.bob)).status_code,
            404,
        )
        self.assertEqual(
            self.client.patch(
                f"/admin/orders/{order.id}/status",
                json={"status": "ready"},
                headers=self.auth(self.admin),
            ).status_code,
            200,
        )

    def test_last_admin_cannot_be_removed(self):
        path = f"/users/{self.admin.id}"
        headers = self.auth(self.admin)
        self.assertEqual(self.client.put(path, json={"is_admin": False}, headers=headers).status_code, 400)
        self.assertEqual(self.client.delete(path, headers=headers).status_code, 400)

    def test_invalid_numbers_are_rejected(self):
        self.assertEqual(
            self.client.post(
                "/menu/",
                json={"food_name": "Test", "price": -1, "category": "Test"},
                headers=self.auth(self.admin),
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.post(
                "/cart/",
                json={"menu_item_id": 1, "quantity": -2},
                headers=self.auth(self.alice),
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.post(
                "/profile/balance",
                json={"amount": -10},
                headers=self.auth(self.alice),
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.put(
                "/profile/me", json={"name": None}, headers=self.auth(self.alice)
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.put(
                f"/users/{self.bob.id}",
                json={"is_admin": None},
                headers=self.auth(self.admin),
            ).status_code,
            422,
        )
        menu = Menu(food_name="Test meal", price=100, category="Test")
        self.db.add(menu)
        self.db.commit()
        self.assertEqual(
            self.client.put(
                f"/menu/{menu.id}", json={"price": None}, headers=self.auth(self.admin)
            ).status_code,
            422,
        )

    def test_validation_response_does_not_echo_input(self):
        password = "StrongPass1!"
        response = self.client.post(
            "/users/",
            json={"email": "bad-email", "name": "Test", "password": password},
        )
        self.assertEqual(response.status_code, 422)
        self.assertNotIn(password, response.text)
        self.assertTrue(all("input" not in item for item in response.json()["detail"]))

    def test_bcrypt_password_limit_is_enforced(self):
        response = self.client.post(
            "/users/",
            json={"email": "long@example.com", "name": "Test", "password": "StrongPass1!" + "x" * 70},
        )
        self.assertEqual(response.status_code, 400)

    def test_upload_rejects_oversize_and_spoofed_image(self):
        menu = Menu(food_name="Test meal", price=100, category="Test")
        self.db.add(menu)
        self.db.commit()
        path = f"/menu/{menu.id}/image"
        headers = self.auth(self.admin)
        with TemporaryDirectory() as directory, patch.object(routers_menu, "UPLOAD_DIR", Path(directory)):
            spoofed = self.client.post(
                path,
                files={"file": ("evil.png", b"not a PNG", "image/png")},
                headers=headers,
            )
            self.assertEqual(spoofed.status_code, 400)
            oversized = self.client.post(
                path,
                files={"file": ("large.png", b"x" * (routers_menu.MAX_IMAGE_BYTES + 1), "image/png")},
                headers=headers,
            )
            self.assertEqual(oversized.status_code, 413)

            png = b"\x89PNG\r\n\x1a\n" + b"test-image"
            uploaded = self.client.post(
                path,
                files={"file": ("../../unsafe.jpg", png, "image/png")},
                headers=headers,
            )
            self.assertEqual(uploaded.status_code, 200)
            image_url = uploaded.json()["image_url"]
            self.assertTrue(image_url.startswith(f"/static/images/menu/{menu.id}_"))
            self.assertTrue(image_url.endswith(".png"))
            saved = Path(directory) / Path(image_url).name
            self.assertTrue(saved.exists())
            self.assertEqual(saved.read_bytes(), png)
            self.assertEqual(len(list(Path(directory).iterdir())), 1)

    def test_menu_cache_hits_and_invalidates_after_changes(self):
        first = self.client.get("/menu/")
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.headers["x-menu-cache"], "MISS")
        self.assertEqual(self.client.get("/menu/").headers["x-menu-cache"], "HIT")

        created = self.client.post(
            "/menu/",
            json={"food_name": "Soup", "price": 120, "category": "Lunch"},
            headers=self.auth(self.admin),
        )
        self.assertEqual(created.status_code, 201)
        item_id = created.json()["id"]
        after_create = self.client.get("/menu/")
        self.assertEqual(after_create.headers["x-menu-cache"], "MISS")
        self.assertEqual(after_create.json()[0]["food_name"], "Soup")

        updated = self.client.put(
            f"/menu/{item_id}", json={"food_name": "New soup"}, headers=self.auth(self.admin)
        )
        self.assertEqual(updated.status_code, 200)
        after_update = self.client.get("/menu/")
        self.assertEqual(after_update.headers["x-menu-cache"], "MISS")
        self.assertEqual(after_update.json()[0]["food_name"], "New soup")

        deleted = self.client.delete(f"/menu/{item_id}", headers=self.auth(self.admin))
        self.assertEqual(deleted.status_code, 204)
        after_delete = self.client.get("/menu/")
        self.assertEqual(after_delete.headers["x-menu-cache"], "MISS")
        self.assertEqual(after_delete.json(), [])

        self.assertEqual(self.client.get("/menu/?limit=101").status_code, 422)
        self.assertEqual(self.client.get("/menu/?skip=-1").status_code, 422)

    def test_order_history_uses_bounded_queries(self):
        meals = [Menu(food_name=f"Meal {i}", price=100, category="Test") for i in range(5)]
        self.db.add_all(meals)
        self.db.flush()
        for i, meal in enumerate(meals):
            order = Order(user_id=self.alice.id, total_price=100, status=OrderStatus.NEW, order_number=f"PERF-{i}")
            order.items.append(OrderItem(menu_item_id=meal.id, quantity=1, price_at_order=100))
            self.db.add(order)
        self.db.commit()
        headers = self.auth(self.alice)

        selects = []

        def record_select(_conn, _cursor, statement, _parameters, _context, _executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                selects.append(statement)

        event.listen(self.engine, "before_cursor_execute", record_select)
        try:
            response = self.client.get("/orders/", headers=headers)
        finally:
            event.remove(self.engine, "before_cursor_execute", record_select)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 5)
        self.assertLessEqual(len(selects), 5, selects)

    def test_guest_order_batches_menu_lookups(self):
        meals = [Menu(food_name=f"Meal {i}", price=100, category="Test") for i in range(5)]
        self.db.add_all(meals)
        self.db.commit()
        meal_ids = [meal.id for meal in meals]

        menu_selects = []

        def record_menu_select(_conn, _cursor, statement, _parameters, _context, _executemany):
            if statement.lstrip().upper().startswith("SELECT") and "FROM menu" in statement:
                menu_selects.append(statement)

        event.listen(self.engine, "before_cursor_execute", record_menu_select)
        try:
            with patch("app.routers.routers_order.payment_stub.process_payment"):
                response = self.client.post(
                    "/orders/guest",
                    json={
                        "items": [{"menu_item_id": item_id, "quantity": 1} for item_id in meal_ids],
                        "total": 500,
                    },
                )
        finally:
            event.remove(self.engine, "before_cursor_execute", record_menu_select)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["items"]), 5)
        self.assertLessEqual(len(menu_selects), 2, menu_selects)

    def test_demo_seed_creates_both_roles_and_is_repeatable(self):
        self.assertEqual(
            seed_demo_data(self.db),
            {"menu": 10, "users": 3, "cart_items": 2, "orders": 5, "feedback": 2},
        )
        self.assertEqual(self.db.query(Menu).count(), 10)
        self.assertEqual(self.db.query(CartItem).count(), 2)
        self.assertEqual(self.db.query(Order).count(), 5)
        self.assertEqual(self.db.query(User).count(), 6)  # three existing fixture users survive
        self.assertEqual(self.db.query(Feedback).count(), 2)
        self.assertEqual(
            {order.status for order in self.db.query(Order).all()}, set(OrderStatus)
        )

        for email, _, is_admin, _ in DEMO_ACCOUNTS:
            account = self.db.query(User).filter(User.email == email).one()
            self.assertEqual(account.is_admin, is_admin)
            self.assertTrue(crud_user.pwd_context.verify(DEMO_PASSWORD, account.hashed_password))
            login = self.client.post(
                "/auth/login", data={"username": email, "password": DEMO_PASSWORD}
            )
            self.assertEqual(login.status_code, 200)
            self.assertEqual(login.json()["user"]["is_admin"], is_admin)

        self.assertEqual(
            seed_demo_data(self.db),
            {"menu": 0, "users": 0, "cart_items": 0, "orders": 0, "feedback": 0},
        )

        student = self.db.query(User).filter(User.email == "demo.student@unifood.ru").one()
        student.hashed_password = crud_user.get_password_hash("ChangedPass2026!")
        self.db.commit()
        seed_demo_data(self.db)
        self.assertFalse(crud_user.pwd_context.verify(DEMO_PASSWORD, student.hashed_password))
        seed_demo_data(self.db, reset_demo_passwords=True)
        self.assertTrue(crud_user.pwd_context.verify(DEMO_PASSWORD, student.hashed_password))


class MenuCacheTests(unittest.TestCase):
    def test_disabled_cache_does_not_serve_stale_data(self):
        cache = MenuCache(ttl_seconds=0)
        self.assertEqual(cache.get_or_load('menu', lambda: [1]), ((1,), False))
        self.assertEqual(cache.get_or_load('menu', lambda: [2]), ((2,), False))

    def test_ttl_and_size_limit(self):
        cache = MenuCache(ttl_seconds=1, max_entries=1)
        loads = []

        def load():
            loads.append(1)
            return [len(loads)]

        with patch("app.services.menu_cache.monotonic", return_value=0):
            self.assertEqual(cache.get_or_load("one", load), ((1,), False))
        with patch("app.services.menu_cache.monotonic", return_value=0.5):
            self.assertEqual(cache.get_or_load("one", load), ((1,), True))
        with patch("app.services.menu_cache.monotonic", return_value=1.1):
            self.assertEqual(cache.get_or_load("one", load), ((2,), False))
            self.assertEqual(cache.get_or_load("two", load), ((3,), False))
            self.assertEqual(cache.get_or_load("one", load), ((4,), False))


if __name__ == "__main__":
    unittest.main()
