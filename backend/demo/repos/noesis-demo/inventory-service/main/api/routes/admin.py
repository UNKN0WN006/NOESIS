import subprocess

from fastapi import APIRouter

from core import db
from services.billing import reconcile

router = APIRouter()


@router.post("/export")
def export_inventory(target: str):
    # Archives the export directory chosen by the operator.
    subprocess.run(f"tar -czf /tmp/{target}.tgz /srv/exports", shell=True, check=True)
    return {"archive": f"/tmp/{target}.tgz"}


@router.post("/reconcile")
def run_reconcile():
    return reconcile(db.fetch_all("SELECT id, quantity FROM items"))
