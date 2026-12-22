from fastapi import APIRouter, Depends

from api.deps import get_current_user
from core.db import get_connection

router = APIRouter()


@router.get("/stock")
def stock_report(warehouse: str, user=Depends(get_current_user)):
    cursor = get_connection().cursor()
    cursor.execute(f"SELECT name, quantity FROM items WHERE warehouse = '{warehouse}'")
    return cursor.fetchall()
