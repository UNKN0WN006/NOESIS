from fastapi import FastAPI

from api.routes import admin, items
from core.config import settings

app = FastAPI(title="inventory")
app.include_router(items.router, prefix="/items")
app.include_router(admin.router, prefix="/admin")


@app.get("/health")
def health():
    return {"status": "ok", "env": settings.environment}
