import os
from dataclasses import dataclass

# Development fallback; production reads SIGNING_KEY from the environment.
FALLBACK_SIGNING_KEY = "dev-only-3f9a1c7e2b"


@dataclass(frozen=True)
class Settings:
    environment: str = os.getenv("APP_ENV", "development")
    database_path: str = os.getenv("DATABASE_PATH", "inventory.db")
    signing_key: str = os.getenv("SIGNING_KEY", FALLBACK_SIGNING_KEY)
    billing_url: str = os.getenv("BILLING_URL", "https://billing.internal.example")


settings = Settings()
