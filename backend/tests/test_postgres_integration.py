"""Real PostgreSQL checkout/refund flow. Set TEST_DATABASE_URL for a dedicated *_test DB."""

import os
import unittest

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg2://test:test@localhost/test")
os.environ.setdefault("SECRET_KEY", "test-only-signing-key-long-enough")

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.crud.crud_order import create_order_from_cart, update_order_status
from app.db import Base
from app.models import CartItem, Menu, User
from app.models.models_order import OrderStatus


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL is not set")
class PostgreSQLOrderFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        url = make_url(os.environ["TEST_DATABASE_URL"])
        if url.get_backend_name() != "postgresql" or not url.database.endswith("_test"):
            raise RuntimeError("TEST_DATABASE_URL must point to a dedicated PostgreSQL *_test database")
        cls.engine = create_engine(url)
        Base.metadata.drop_all(cls.engine)
        Base.metadata.create_all(cls.engine)
        cls.sessions = sessionmaker(bind=cls.engine)

    @classmethod
    def tearDownClass(cls):
        Base.metadata.drop_all(cls.engine)
        cls.engine.dispose()

    def test_checkout_and_cancellation_refund(self):
        with self.sessions() as db:
            user = User(email="pg-test@example.com", name="PG test", hashed_password="unused", balance=500)
            dish = Menu(food_name="Integration dish", price=125, category="Test")
            db.add_all([user, dish])
            db.flush()
            db.add(CartItem(user_id=user.id, menu_item_id=dish.id, quantity=2))
            db.commit()

            order = create_order_from_cart(db, user.id)
            self.assertEqual(order.total_price, 250)
            self.assertEqual(order.status, OrderStatus.NEW)
            self.assertEqual(db.get(User, user.id).balance, 250)
            self.assertEqual(db.query(CartItem).count(), 0)

            cancelled = update_order_status(db, order.id, OrderStatus.CANCELLED, user_id=user.id)
            self.assertEqual(cancelled.status, OrderStatus.CANCELLED)
            self.assertEqual(db.get(User, user.id).balance, 500)
            with self.assertRaises(ValueError):
                update_order_status(db, order.id, OrderStatus.COMPLETED)
