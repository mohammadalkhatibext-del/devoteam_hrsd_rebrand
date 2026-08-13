"""Auth router — username/password login for the 10 PoC test accounts.

This is a stop-gap until the client provides their SSO endpoint. The 10
test accounts and their passwords live in backend/auth/test_users.py.
The users themselves are seeded in
scripts/migrations/2026-04-22_seed_test_users.sql so each login can mint a
JWT whose `sub` claim resolves to a real users row.

Endpoints:
    POST /auth/login   { username, password } → { access_token, user }
    GET  /auth/me                              → current authenticated user
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from jose import jwt
from pydantic import BaseModel

from auth.dependencies import get_current_user
from auth.test_users import verify
from db.pool import fetchone, get_db

router = APIRouter(prefix="/auth", tags=["Auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class UserOut(BaseModel):
    user_id:      str
    sso_subject:  str
    display_name: str
    role:         str


class LoginResponse(BaseModel):
    access_token: str
    token_type:   str = "bearer"
    user:         UserOut


def _issue_token(user_id: str, role: str) -> str:
    secret    = os.environ.get("JWT_SECRET_KEY", "dev-secret-change-in-production")
    algorithm = os.environ.get("JWT_ALGORITHM", "HS256")
    return jwt.encode({"sub": user_id, "role": role}, secret, algorithm=algorithm)


@router.post(
    "/login",
    response_model=LoginResponse,
    summary="Username/password login (PoC test accounts)",
    description=(
        "Validates the credentials against the in-code test_users map and, if "
        "valid, looks up the matching row in the users table to mint a JWT "
        "with `sub = user_id` and `role` from the DB row. "
        "Will be replaced by the client's SSO callback when ready."
    ),
    responses={
        200: {"description": "Login successful"},
        401: {"description": "Invalid username or password"},
        404: {"description": "User row not found in DB — run the seed migration"},
    },
)
async def login(
    body: LoginRequest,
    conn = Depends(get_db),
) -> LoginResponse:
    record = verify(body.username, body.password)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    row = await fetchone(
        conn,
        """
        SELECT user_id, sso_subject_id, display_name, role
        FROM users
        WHERE user_id = :1 AND is_active = 1
        """,
        [record.user_id],
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "Test user row missing — run "
                "scripts/migrations/2026-04-22_seed_test_users.sql."
            ),
        )

    token = _issue_token(row["user_id"], row["role"])
    return LoginResponse(
        access_token=token,
        user=UserOut(
            user_id=row["user_id"],
            sso_subject=row["sso_subject_id"],
            display_name=row["display_name"],
            role=row["role"],
        ),
    )


@router.get(
    "/me",
    response_model=UserOut,
    summary="Return the currently authenticated user",
    responses={
        200: {"description": "Current user"},
        401: {"description": "Invalid or missing JWT"},
        404: {"description": "User no longer exists"},
    },
)
async def me(
    current_user: dict[str, Any] = Depends(get_current_user),
    conn = Depends(get_db),
) -> UserOut:
    row = await fetchone(
        conn,
        """
        SELECT user_id, sso_subject_id, display_name, role
        FROM users
        WHERE user_id = :1 AND is_active = 1
        """,
        [str(current_user["user_id"])],
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    return UserOut(
        user_id=row["user_id"],
        sso_subject=row["sso_subject_id"],
        display_name=row["display_name"],
        role=row["role"],
    )
