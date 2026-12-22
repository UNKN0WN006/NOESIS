from fastapi import APIRouter

from core import db
from services.billing import reconcile

router = APIRouter()


@router.post("/reconcile")
def run_reconcile():
    return reconcile(db.fetch_all("SELECT id, quantity FROM items"))
