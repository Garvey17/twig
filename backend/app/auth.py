"""
FastAPI authentication — GitHub OAuth 2.0 + secure session cookies.

Flow:
  GET /api/auth/github  → redirect to GitHub
  GET /api/auth/callback/github  → exchange code, upsert user, set session cookie
  GET /api/auth/google  → redirect to Google
  GET /api/auth/callback/google → exchange code, upsert user, set session cookie
  POST /api/auth/logout  → clear cookie
  GET /api/auth/me  → return current user or 401
"""
import hmac
import hashlib
import json
import os
import base64
import time
from datetime import datetime
from typing import Optional

import httpx
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlmodel import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_session
from app.models import User, Account
from app.crypto import encrypt

router = APIRouter(tags=["auth"])

COOKIE_NAME = "twig_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 7  # 7 days


# ─── Session helpers ─────────────────────────────────────────────────────────

def _sign_session(payload: dict) -> str:
    """HMAC-SHA256 signed session token stored in the cookie."""
    raw = json.dumps(payload, separators=(",", ":")).encode()
    b64 = base64.b64encode(raw).decode()
    sig = hmac.new(
        settings.NEXTAUTH_SECRET.encode(), b64.encode(), hashlib.sha256
    ).hexdigest()
    return f"{b64}.{sig}"


def _verify_session(token: str) -> Optional[dict]:
    """Returns decoded payload if signature is valid, else None."""
    try:
        b64, sig = token.rsplit(".", 1)
        expected = hmac.new(
            settings.NEXTAUTH_SECRET.encode(), b64.encode(), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        raw = base64.b64decode(b64)
        return json.loads(raw)
    except Exception:
        return None


def set_session_cookie(response: Response, user_id: str, email: str):
    payload = {"userId": user_id, "email": email, "iat": int(time.time())}
    token = _sign_session(payload)
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=False,  # Set to True in production (HTTPS)
    )


# ─── Dependency ───────────────────────────────────────────────────────────────

async def get_current_user(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> User:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="Unauthorized — no session")
    payload = _verify_session(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Unauthorized — invalid session")
    user_id = payload.get("userId")
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized — user not found")
    return user


# ─── Upsert helpers ───────────────────────────────────────────────────────────

async def upsert_user_and_account(
    db: AsyncSession,
    *,
    email: str,
    name: Optional[str],
    avatar_url: Optional[str],
    provider: str,
    provider_account_id: str,
    access_token: str,
    refresh_token: Optional[str] = None,
    scope: Optional[str] = None,
) -> User:
    # Find or create user by email
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    now_dt = datetime.utcnow()

    if user:
        user.name = name or user.name
        user.avatarUrl = avatar_url or user.avatarUrl
        user.updatedAt = now_dt
        db.add(user)
    else:
        user = User(email=email, name=name, avatarUrl=avatar_url)
        db.add(user)
        await db.flush()  # get user.id

    # Upsert account
    acc_result = await db.execute(
        select(Account).where(
            Account.provider == provider,
            Account.providerAccountId == provider_account_id,
        )
    )
    account = acc_result.scalar_one_or_none()
    enc_access = encrypt(access_token)
    enc_refresh = encrypt(refresh_token) if refresh_token else None

    if account:
        account.accessToken = enc_access
        account.refreshToken = enc_refresh or account.refreshToken
        account.scope = scope
        db.add(account)
    else:
        account = Account(
            userId=user.id,
            provider=provider,
            providerAccountId=provider_account_id,
            accessToken=enc_access,
            refreshToken=enc_refresh,
            scope=scope,
        )
        db.add(account)

    await db.commit()
    await db.refresh(user)
    return user


# ─── GitHub OAuth ─────────────────────────────────────────────────────────────

@router.get("/api/auth/github")
async def github_login():
    params = {
        "client_id": settings.GITHUB_CLIENT_ID,
        "redirect_uri": f"{settings.NEXTAUTH_URL}/api/auth/callback/github",
        "scope": "read:user user:email repo",
    }
    from urllib.parse import urlencode
    return RedirectResponse(f"https://github.com/login/oauth/authorize?{urlencode(params)}")


@router.get("/api/auth/callback/github")
async def github_callback(
    code: str,
    db: AsyncSession = Depends(get_session),
):
    response = RedirectResponse(url=f"{settings.NEXTAUTH_URL}/twitter")

    async with httpx.AsyncClient() as client:
        # Exchange code for token
        token_res = await client.post(
            "https://github.com/login/oauth/access_token",
            headers={"Accept": "application/json"},
            data={
                "client_id": settings.GITHUB_CLIENT_ID,
                "client_secret": settings.GITHUB_CLIENT_SECRET,
                "code": code,
                "redirect_uri": f"{settings.NEXTAUTH_URL}/api/auth/callback/github",
            },
        )
        token_data = token_res.json()
        access_token = token_data.get("access_token")
        if not access_token:
            return RedirectResponse(f"{settings.NEXTAUTH_URL}/login?error=github_token")

        # Fetch user info
        user_res = await client.get(
            "https://api.github.com/user",
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        )
        gh_user = user_res.json()

        # Fetch primary email if not in profile
        email = gh_user.get("email")
        if not email:
            emails_res = await client.get(
                "https://api.github.com/user/emails",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            emails = emails_res.json()
            primary = next((e for e in emails if e.get("primary") and e.get("verified")), None)
            email = primary["email"] if primary else None

        if not email:
            return RedirectResponse(f"{settings.NEXTAUTH_URL}/login?error=no_email")

    user = await upsert_user_and_account(
        db,
        email=email,
        name=gh_user.get("name") or gh_user.get("login"),
        avatar_url=gh_user.get("avatar_url"),
        provider="github",
        provider_account_id=str(gh_user["id"]),
        access_token=access_token,
        scope="read:user user:email repo",
    )

    set_session_cookie(response, user.id, user.email)
    return response


# ─── Google OAuth ─────────────────────────────────────────────────────────────

@router.get("/api/auth/google")
async def google_login():
    from urllib.parse import urlencode
    params = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": f"{settings.NEXTAUTH_URL}/api/auth/callback/google",
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "offline",
    }
    return RedirectResponse(f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}")


@router.get("/api/auth/callback/google")
async def google_callback(
    code: str,
    db: AsyncSession = Depends(get_session),
):
    response = RedirectResponse(url=f"{settings.NEXTAUTH_URL}/connect-github")

    async with httpx.AsyncClient() as client:
        token_res = await client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "redirect_uri": f"{settings.NEXTAUTH_URL}/api/auth/callback/google",
                "grant_type": "authorization_code",
            },
        )
        token_data = token_res.json()
        access_token = token_data.get("access_token")
        if not access_token:
            return RedirectResponse(f"{settings.NEXTAUTH_URL}/login?error=google_token")

        userinfo_res = await client.get(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        g_user = userinfo_res.json()
        email = g_user.get("email")
        if not email:
            return RedirectResponse(f"{settings.NEXTAUTH_URL}/login?error=no_email")

    user = await upsert_user_and_account(
        db,
        email=email,
        name=g_user.get("name"),
        avatar_url=g_user.get("picture"),
        provider="google",
        provider_account_id=g_user["id"],
        access_token=access_token,
        refresh_token=token_data.get("refresh_token"),
        scope="openid email profile",
    )

    set_session_cookie(response, user.id, user.email)
    return response


# ─── Logout ───────────────────────────────────────────────────────────────────

@router.post("/api/auth/logout")
async def logout():
    response = RedirectResponse(url=f"{settings.NEXTAUTH_URL}/login", status_code=302)
    response.delete_cookie(COOKIE_NAME)
    return response


# ─── Me ───────────────────────────────────────────────────────────────────────

@router.get("/api/auth/me")
async def me(current_user: User = Depends(get_current_user)):
    return {
        "id": current_user.id,
        "email": current_user.email,
        "name": current_user.name,
        "avatarUrl": current_user.avatarUrl,
    }
