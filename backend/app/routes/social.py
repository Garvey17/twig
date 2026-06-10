import logging
import base64
import hashlib
from datetime import datetime, timedelta
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlmodel import select
from sqlalchemy.ext.asyncio import AsyncSession
import httpx
from app.config import settings
from app.database import get_session
from app.models import User, SocialConnection
from app.auth import get_current_user
from app.crypto import encrypt, decrypt
from app.services.social_service import SocialService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/social", tags=["social"])

# In-memory session store for PKCE verifiers to keep it stateless but functional
# In production, this would be backed by Redis or database.
_pkce_store = {}

class DiscordConnectPayload(BaseModel):
    webhookUrl: str
    channelName: str
    serverId: Optional[str] = None

@router.get("/status")
async def get_social_status(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """Returns the connection status and metadata for all platforms."""
    result = await db.execute(
        select(SocialConnection).where(
            SocialConnection.userId == current_user.id,
            SocialConnection.isActive == True
        )
    )
    connections = result.scalars().all()
    
    status = {
        "twitter": None,
        "discord": None
    }
    
    for conn in connections:
        if conn.platform == "twitter":
            status["twitter"] = {
                "id": conn.id,
                "username": conn.twitterUsername,
                "connectedAt": conn.connectedAt.isoformat() + "Z"
            }
        elif conn.platform == "discord":
            status["discord"] = {
                "id": conn.id,
                "channelName": conn.discordChannelName,
                "connectedAt": conn.connectedAt.isoformat() + "Z"
            }
            
    return status

# ─── Twitter OAuth 2.0 PKCE ───────────────────────────────────────────────────

@router.get("/twitter/connect")
async def twitter_connect(
    userId: str,  # Passed by frontend to correlate session
):
    """
    Initiates Twitter OAuth 2.0 PKCE flow.
    Generates a code verifier and redirects the user to Twitter.
    """
    import secrets
    # 1. Generate PKCE parameters
    code_verifier = secrets.token_urlsafe(64)
    # Calculate SHA256 code challenge
    sha256_hash = hashlib.sha256(code_verifier.encode("utf-8")).digest()
    code_challenge = base64.urlsafe_b64encode(sha256_hash).decode("utf-8").replace("=", "")
    
    # Store verifier associated with this user
    _pkce_store[userId] = code_verifier
    
    # 2. Build Twitter Authorize URL
    from urllib.parse import urlencode
    params = {
        "response_type": "code",
        "client_id": settings.TWITTER_CLIENT_ID,
        "redirect_uri": settings.TWITTER_CALLBACK_URL,
        "scope": "tweet.read tweet.write users.read offline.access",
        "state": userId,  # pass userId as state to retrieve in callback
        "code_challenge": code_challenge,
        "code_challenge_method": "S256"
    }
    
    auth_url = f"https://twitter.com/i/oauth2/authorize?{urlencode(params)}"
    logger.info(f"Redirecting user {userId} to Twitter authorization")
    return RedirectResponse(auth_url)

@router.get("/twitter/callback")
async def twitter_callback(
    code: str,
    state: str,  # this contains the userId we passed
    db: AsyncSession = Depends(get_session)
):
    """Exchanges authorization code for access/refresh tokens and upserts SocialConnection."""
    user_id = state
    code_verifier = _pkce_store.pop(user_id, None)
    
    if not code_verifier:
        logger.error(f"PKCE code verifier not found for user {user_id}")
        return RedirectResponse(f"{settings.NEXTAUTH_URL}/twitter?error=pkce_missing")
        
    async with httpx.AsyncClient() as client:
        # Exchange code for tokens
        token_url = "https://api.twitter.com/2/oauth2/token"
        data = {
            "code": code,
            "grant_type": "authorization_code",
            "client_id": settings.TWITTER_CLIENT_ID,
            "redirect_uri": settings.TWITTER_CALLBACK_URL,
            "code_verifier": code_verifier
        }
        
        headers = {
            "Content-Type": "application/x-www-form-urlencoded"
        }
        
        # If client secret is configured, use it (optional for OAuth 2.0 public vs confidential)
        auth = (settings.TWITTER_CLIENT_ID, settings.TWITTER_CLIENT_SECRET) if settings.TWITTER_CLIENT_SECRET else None
        
        token_res = await client.post(token_url, data=data, headers=headers, auth=auth)
        
        if token_res.status_code != 200:
            logger.error(f"Failed to exchange Twitter code: {token_res.text}")
            return RedirectResponse(f"{settings.NEXTAUTH_URL}/twitter?error=token_exchange")
            
        token_data = token_res.json()
        access_token = token_data["access_token"]
        refresh_token = token_data.get("refresh_token")
        expires_in = token_data.get("expires_in", 7200)
        
        # Get user profile information to fetch username
        user_res = await client.get(
            "https://api.twitter.com/2/users/me",
            headers={"Authorization": f"Bearer {access_token}"}
        )
        
        if user_res.status_code != 200:
            logger.error(f"Failed to fetch Twitter profile: {user_res.text}")
            return RedirectResponse(f"{settings.NEXTAUTH_URL}/twitter?error=profile_fetch")
            
        profile_data = user_res.json().get("data", {})
        twitter_user_id = profile_data.get("id")
        twitter_username = profile_data.get("username")
        
    # Upsert SocialConnection in DB
    result = await db.execute(
        select(SocialConnection).where(
            SocialConnection.userId == user_id,
            SocialConnection.platform == "twitter"
        )
    )
    conn = result.scalar_one_or_none()
    
    enc_access = encrypt(access_token)
    enc_refresh = encrypt(refresh_token) if refresh_token else None
    expires_at = datetime.utcnow() + timedelta(seconds=expires_in)
    
    if conn:
        conn.twitterAccessToken = enc_access
        conn.twitterRefreshToken = enc_refresh or conn.twitterRefreshToken
        conn.twitterTokenExpiresAt = expires_at
        conn.twitterUserId = twitter_user_id
        conn.twitterUsername = twitter_username
        conn.isActive = True
        conn.updatedAt = datetime.utcnow()
        db.add(conn)
    else:
        conn = SocialConnection(
            userId=user_id,
            platform="twitter",
            twitterAccessToken=enc_access,
            twitterRefreshToken=enc_refresh,
            twitterTokenExpiresAt=expires_at,
            twitterUserId=twitter_user_id,
            twitterUsername=twitter_username,
            isActive=True
        )
        db.add(conn)
        
    await db.commit()
    logger.info(f"Twitter account @{twitter_username} successfully connected for user {user_id}")
    
    return RedirectResponse(f"{settings.NEXTAUTH_URL}/twitter?success=true")

@router.delete("/twitter/disconnect")
async def disconnect_twitter(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """Disconnects the user's Twitter account."""
    result = await db.execute(
        select(SocialConnection).where(
            SocialConnection.userId == current_user.id,
            SocialConnection.platform == "twitter"
        )
    )
    conn = result.scalar_one_or_none()
    
    if not conn:
        raise HTTPException(status_code=404, detail="Twitter connection not found")
        
    conn.isActive = False
    conn.twitterAccessToken = None
    conn.twitterRefreshToken = None
    conn.twitterTokenExpiresAt = None
    conn.updatedAt = datetime.utcnow()
    
    db.add(conn)
    await db.commit()
    return {"message": "Twitter disconnected successfully", "success": True}

# ─── Discord Webhook Integration ──────────────────────────────────────────────

@router.post("/discord/connect")
async def connect_discord(
    payload: DiscordConnectPayload,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """Connects a Discord channel using a Webhook URL."""
    # Find existing Discord connection
    result = await db.execute(
        select(SocialConnection).where(
            SocialConnection.userId == current_user.id,
            SocialConnection.platform == "discord"
        )
    )
    conn = result.scalar_one_or_none()
    
    enc_webhook = encrypt(payload.webhookUrl)
    
    if conn:
        conn.discordWebhookUrl = enc_webhook
        conn.discordChannelName = payload.channelName
        conn.discordServerId = payload.serverId
        conn.isActive = True
        conn.updatedAt = datetime.utcnow()
        db.add(conn)
    else:
        conn = SocialConnection(
            userId=current_user.id,
            platform="discord",
            discordWebhookUrl=enc_webhook,
            discordChannelName=payload.channelName,
            discordServerId=payload.serverId,
            isActive=True
        )
        db.add(conn)
        
    await db.commit()
    logger.info(f"Discord webhook for channel #{payload.channelName} connected for user {current_user.id}")
    return {"message": "Discord webhook connected successfully", "success": True}

@router.delete("/discord/disconnect")
async def disconnect_discord(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """Disconnects the user's Discord integration."""
    result = await db.execute(
        select(SocialConnection).where(
            SocialConnection.userId == current_user.id,
            SocialConnection.platform == "discord"
        )
    )
    conn = result.scalar_one_or_none()
    
    if not conn:
        raise HTTPException(status_code=404, detail="Discord connection not found")
        
    conn.isActive = False
    conn.discordWebhookUrl = None
    conn.discordChannelName = None
    conn.discordServerId = None
    conn.updatedAt = datetime.utcnow()
    
    db.add(conn)
    await db.commit()
    return {"message": "Discord disconnected successfully", "success": True}

# ─── Social Verification Testing ──────────────────────────────────────────────

@router.post("/{platform}/test")
async def test_social_connection(
    platform: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """Sends a static verification post to the specified social platform."""
    if platform.lower() not in ["twitter", "discord"]:
        raise HTTPException(status_code=400, detail="Invalid platform — must be twitter or discord")
        
    try:
        success = await SocialService.send_test_post(db, current_user.id, platform.lower())
        return {"message": f"Test post sent to {platform} successfully", "success": success}
    except Exception as e:
        logger.exception(f"Test post failed for platform: {platform}")
        raise HTTPException(status_code=502, detail=f"Failed to send test post: {str(e)}")
