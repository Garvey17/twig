import logging
import httpx
from app.config import settings
from app.models import SocialConnection
from app.crypto import decrypt

logger = logging.getLogger(__name__)

class DiscordService:
    @staticmethod
    async def post_to_discord(conn: SocialConnection, content: str) -> bool:
        """Sends a message to the configured Discord channel using the webhook URL."""
        if not conn.discordWebhookUrl:
            raise Exception("Discord webhook URL not configured")
            
        webhook_url = decrypt(conn.discordWebhookUrl)
        
        if settings.DRY_RUN:
            logger.info(f"[DRY RUN] Discord post to channel {conn.discordChannelName}: {content}")
            return True
            
        payload = {
            "content": content
        }
        
        async with httpx.AsyncClient() as client:
            logger.info(f"Sending message to Discord webhook for channel: {conn.discordChannelName}")
            response = await client.post(webhook_url, json=payload)
            
            if response.status_code not in (200, 204):
                logger.error(f"Failed to post to Discord webhook: {response.text}")
                raise Exception(f"Discord API Error: {response.status_code} - {response.text}")
                
            logger.info("Successfully posted message to Discord channel")
            return True
