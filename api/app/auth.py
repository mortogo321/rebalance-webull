from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.settings import settings


def get_user_id(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())],
) -> UUID:
    """Check the token of the login service, and return the ID of its user."""
    try:
        claims = jwt.decode(
            credentials.credentials,
            settings.JWT_SECRET.get_secret_value(),
            algorithms=["HS256"],
            audience="authenticated",
            options={"require": ["exp", "sub"]},
        )
        return UUID(claims["sub"])
    except jwt.InvalidTokenError, ValueError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please log in again") from None


UserId = Annotated[UUID, Depends(get_user_id)]
