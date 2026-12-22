from fastapi import APIRouter, Depends, HTTPException

from api.deps import get_current_user
from core import db
from core.models import ItemCreate, ItemOut

router = APIRouter()


@router.get("/{item_id}", response_model=ItemOut)
def read_item(item_id: int, user=Depends(get_current_user)):
    row = db.fetch_one("SELECT id, name, quantity FROM items WHERE id = ?", (item_id,))
    if row is None:
        raise HTTPException(status_code=404)
    return ItemOut(**row)


@router.post("/", response_model=ItemOut)
def create_item(item: ItemCreate, user=Depends(get_current_user)):
    item_id = db.execute("INSERT INTO items (name, quantity) VALUES (?, ?)", (item.name, item.quantity))
    return ItemOut(id=item_id, **item.model_dump())
