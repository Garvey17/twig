import logging
from typing import Dict, Any, Optional
from datetime import datetime, timedelta
import httpx
from sqlmodel import Session
from app.config import settings
from app.models import SocialConnection
from app.crypto import encrypt, decrypt

logger = logging.getLogger(__name__)

class TwitterService:
    @staticmethod
    async def refresh_token(conn: SocialConnection, db: Session) -> str:
        """
        Refreshes the Twitter OAuth 2.0 access token using the stored refresh token.
        Saves the new tokens back to the database.
        """
        if not conn.twitterRefreshToken:
            raise Exception("No Twitter refresh token available")
            
        refresh_token_dec = decrypt(conn.twitterRefreshToken)
        
        # Twitter OAuth 2.0 Token Endpoint
        url = "https://api.twitter.com/2/oauth2/token"
        
        # Prepare request details
        data = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token_dec,
            "client_id": settings.TWITTER_CLIENT_ID,
        }
        
        headers = {
            "Content-Type": "application/x-www-form-urlencoded"
        }
        
        # If client secret is configured, use it (optional for OAuth 2.0 public vs confidential)
        if settings.TWITTER_CLIENT_SECRET:
            auth = (settings.TWITTER_CLIENT_ID, settings.TWITTER_CLIENT_SECRET)
        else:
            auth = None
            
        async with httpx.AsyncClient() as client:
            logger.info("Refreshing Twitter OAuth 2.0 access token")
            response = await client.post(url, data=data, headers=headers, auth=auth)
            
            if response.status_code != 200:
                logger.error(f"Failed to refresh Twitter token: {response.text}")
                raise Exception(f"Twitter refresh failed: {response.text}")
                
            token_data = response.json()
            
            # Save new tokens
            conn.twitterAccessToken = encrypt(token_data["access_token"])
            if "refresh_token" in token_data:
                conn.twitterRefreshToken = encrypt(token_data["refresh_token"])
                
            expires_in = token_data.get("expires_in", 7200)
            conn.twitterTokenExpiresAt = datetime.utcnow() + timedelta(seconds=expires_in)
            conn.updatedAt = datetime.utcnow()
            
            db.add(conn)
            db.commit()
            db.refresh(conn)
            
            return token_data["access_token"]

    @staticmethod
    async def get_valid_token(conn: SocialConnection, db: Session) -> str:
        """Get a valid access token. Refreshes if expired or close to expiring."""
        if not conn.twitterAccessToken:
            raise Exception("Twitter not connected")
            
        # If token expires in less than 5 minutes, refresh it
        is_expired = (
            not conn.twitterTokenExpiresAt or 
            conn.twitterTokenExpiresAt <= datetime.utcnow() + timedelta(minutes=5)
        )
        
        if is_expired:
            return await TwitterService.refresh_token(conn, db)
            
        return decrypt(conn.twitterAccessToken)

    @staticmethod
    async def post_tweet(conn: SocialConnection, db: Session, content: str) -> str:
        """Post a tweet using the Twitter API v2."""
        if settings.DRY_RUN:
            logger.info(f"[DRY RUN] Twitter post: {content}")
            return "dry_run_tweet_id"

        token = await TwitterService.get_valid_token(conn, db)
        url = "https://api.twitter.com/2/tweets"
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json"
        }
        payload = {"text": content}
        
        async with httpx.AsyncClient() as client:
            logger.info("Posting tweet to Twitter API v2")
            response = await client.post(url, headers=headers, json=payload)
            
            if response.status_code not in (200, 201):
                logger.error(f"Failed to post tweet: {response.text}")
                raise Exception(f"Twitter API Error: {response.status_code} - {response.text}")
                
            res_data = response.json()
            tweet_id = res_data.get("data", {}).get("id", "")
            logger.info(f"Successfully posted tweet: {tweet_id}")
            return tweet_id
