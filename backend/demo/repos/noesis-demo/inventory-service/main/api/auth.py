import jwt

from api.deps import token_from_header
from core.config import settings


def decode_token(token: str) -> dict:
    return jwt.decode(token, settings.signing_key, algorithms=["HS256"])


def authenticate(header: str) -> dict:
    return decode_token(token_from_header(header))
