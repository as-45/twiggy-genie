"""The Commerce REST API (M2). Each route is a thin wrapper: it checks the
token, then calls the same service function the MCP tools will call."""
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.db import get_db
from app.models import User
from app.services import cart as cart_svc
from app.services import catalog, orders

router = APIRouter(prefix="/api", tags=["commerce"])


class AddItemIn(BaseModel):
    dish_id: str
    quantity: int = 1
    replace_cart: bool = False
    avoid_allergens: list[str] = []


class UpdateItemIn(BaseModel):
    quantity: int


class PlaceOrderIn(BaseModel):
    confirmation_id: str = ""
    confirm_high_value: bool = False


@router.get("/restaurants")
def search(q: str | None = None, cuisine: str | None = None, veg_only: bool = False,
           max_price: int | None = None, max_total: int | None = None,
           min_rating: float | None = None, max_eta: int | None = None,
           min_spice: int | None = None, max_spice: int | None = None,
           avoid_allergens: list[str] = Query(default=[]),
           user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return catalog.search_restaurants(
        db, user, query=q, cuisine=cuisine, veg_only=veg_only, max_price=max_price,
        max_total=max_total, min_rating=min_rating, max_eta=max_eta,
        min_spice=min_spice, max_spice=max_spice, avoid_allergens=avoid_allergens)


@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return catalog.get_menu(db, user, restaurant_id)


@router.get("/cart")
def view_cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return cart_svc.view_cart(db, user)


@router.post("/cart/items")
def add_item(body: AddItemIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return cart_svc.add_to_cart(db, user, body.dish_id, body.quantity,
                                body.replace_cart, body.avoid_allergens)


@router.patch("/cart/items/{dish_id}")
def update_item(dish_id: str, body: UpdateItemIn, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    return cart_svc.update_cart_item(db, user, dish_id, body.quantity)


@router.post("/orders/preview")
def preview(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return orders.preview_order(db, user)


@router.post("/orders", status_code=201)
def place(body: PlaceOrderIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return orders.place_order(db, user, body.confirmation_id, body.confirm_high_value)


@router.get("/orders")
def list_orders(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return orders.list_orders(db, user)


@router.get("/orders/{order_id}")
def track(order_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return orders.track_order(db, user, order_id)


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return orders.cancel_order(db, user, order_id)