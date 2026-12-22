import requests

from core.config import settings
from services import notify


def reconcile(rows):
    response = requests.post(f"{settings.billing_url}/reconcile", json=[dict(r) for r in rows], timeout=10)
    notify.send("reconcile", response.status_code)
    return response.json()
