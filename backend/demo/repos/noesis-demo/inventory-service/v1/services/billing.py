import requests

from core.config import settings


def reconcile(rows):
    response = requests.post(f"{settings.billing_url}/reconcile", json=[dict(r) for r in rows], timeout=10)
    return response.json()
