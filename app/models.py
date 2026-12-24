from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime, ForeignKey, Text, JSON
from sqlalchemy.orm import relationship
from app.db import Base
import datetime


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(String, unique=True, nullable=True)
    password_hash = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class Profile(Base):
    __tablename__ = "profiles"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True)
    address = Column(String, nullable=True)
    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)
    city = Column(String, nullable=True)
    diet = Column(String, nullable=True)
    allergens = Column(JSON, nullable=True, default=list)
    default_budget = Column(Integer, nullable=True)


class ApiToken(Base):
    __tablename__ = "api_tokens"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    token_hash = Column(String, unique=True)
    expires_at = Column(DateTime)


class Restaurant(Base):
    __tablename__ = "restaurants"
    id = Column(String, primary_key=True)
    name = Column(String)
    city = Column(String)
    cuisine = Column(String)
    description = Column(Text)
    lat = Column(Float)
    lng = Column(Float)
    rating = Column(Float)
    open_hours = Column(String)
    is_open = Column(Boolean)
    price_band = Column(Integer)


class Dish(Base):
    __tablename__ = "dishes"
    id = Column(String, primary_key=True)
    restaurant_id = Column(String, ForeignKey("restaurants.id"))
    name = Column(String)
    veg_type = Column(String)
    jain_friendly = Column(Boolean)
    spice_level = Column(Integer)
    allergens = Column(JSON, default=list)
    price = Column(Integer)
    prep_minutes = Column(Integer)
    rating = Column(Float)


class Cart(Base):
    __tablename__ = "carts"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True)
    restaurant_id = Column(String, ForeignKey("restaurants.id"), nullable=True)
    extra_allergens = Column(JSON, nullable=True, default=list)
    stricter_diet = Column(String, nullable=True)
    max_total = Column(Integer, nullable=True)


class CartItem(Base):
    __tablename__ = "cart_items"
    id = Column(Integer, primary_key=True)
    cart_id = Column(Integer, ForeignKey("carts.id"))
    dish_id = Column(String, ForeignKey("dishes.id"))
    quantity = Column(Integer, default=0)


class Order(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    restaurant_id = Column(String, ForeignKey("restaurants.id"))
    status = Column(String, default="PLACED")
    total = Column(Integer)
    eta_minutes = Column(Integer)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class OrderItem(Base):
    __tablename__ = "order_items"
    id = Column(Integer, primary_key=True)
    order_id = Column(Integer, ForeignKey("orders.id"))
    dish_id = Column(String, ForeignKey("dishes.id"))
    name = Column(String)
    price = Column(Integer)
    quantity = Column(Integer)


import secrets

class OrderEvent(Base):
    __tablename__ = "order_events"
    id = Column(Integer, primary_key=True)
    order_id = Column(Integer, ForeignKey("orders.id"))
    status = Column(String)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class Confirmation(Base):
    __tablename__ = "confirmations"
    id = Column(String, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    cart_hash = Column(String)
    total = Column(Integer)
    expires_at = Column(DateTime)
    used_at = Column(DateTime, nullable=True)
