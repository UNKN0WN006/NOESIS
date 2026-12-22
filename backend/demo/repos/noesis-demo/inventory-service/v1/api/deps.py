from fastapi import Header, HTTPException

from api import auth


def token_from_header(header: str) -> str:
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401)
    return token


def get_current_user(authorization: str = Header(...)) -> dict:
    return auth.authenticate(authorization)
