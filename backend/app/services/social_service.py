import logging
from datetime import datetime
from sqlmodel import Session, select
from app.models import GeneratedPost, SocialConnection
from app.services.twitter_service import TwitterService
from app.services.discord_service import DiscordService

logger = logging.getLogger(__name__)

class SocialService:
    @staticmethod
    async def publish_post(db: Session, post_id: str) -> GeneratedPost:
        """Publishes a GeneratedPost to its designated platform."""
        result = await db.execute(select(GeneratedPost).where(GeneratedPost.id == post_id))
        post = result.scalar_one_or_none()
        
        if not post:
            raise Exception(f"Post {post_id} not found")
            
        if post.status == "published":
            logger.warning(f"Post {post_id} is already published")
            return post
            
        # Get social connection for user + platform
        conn_res = await db.execute(
            select(SocialConnection).where(
                SocialConnection.userId == post.userId,
                SocialConnection.platform == post.platform.lower(),
                SocialConnection.isActive == True
            )
        )
        conn = conn_res.scalar_one_or_none()
        
        if not conn:
            err_msg = f"No active social connection found for platform: {post.platform}"
            logger.error(err_msg)
            post.status = "failed"
            post.errorMessage = err_msg
            post.updatedAt = datetime.utcnow()
            db.add(post)
            await db.commit()
            await db.refresh(post)
            return post
            
        try:
            logger.info(f"Publishing post {post_id} to {post.platform}")
            if post.platform.lower() == "twitter":
                external_id = await TwitterService.post_tweet(conn, db, post.content)
                post.externalPostId = external_id
            elif post.platform.lower() == "discord":
                await DiscordService.post_to_discord(conn, post.content)
                post.externalPostId = "discord_webhook_delivery"
            else:
                raise Exception(f"Unsupported platform: {post.platform}")
                
            post.status = "published"
            post.publishedAt = datetime.utcnow()
            post.errorMessage = None
            
        except Exception as e:
            logger.exception(f"Error publishing post {post_id} to {post.platform}")
            post.status = "failed"
            post.errorMessage = str(e)
            
        post.updatedAt = datetime.utcnow()
        db.add(post)
        await db.commit()
        await db.refresh(post)
        return post

    @staticmethod
    async def send_test_post(db: Session, user_id: str, platform: str) -> bool:
        """Sends a static test post to verify social connection functionality."""
        conn_res = await db.execute(
            select(SocialConnection).where(
                SocialConnection.userId == user_id,
                SocialConnection.platform == platform.lower(),
                SocialConnection.isActive == True
            )
        )
        conn = conn_res.scalar_one_or_none()
        
        if not conn:
            raise Exception(f"No active social connection found for platform: {platform}")
            
        test_message = f"🚀 Twig Connection Test — successfully connected at {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC!"
        
        if platform.lower() == "twitter":
            await TwitterService.post_tweet(conn, db, test_message)
        elif platform.lower() == "discord":
            await DiscordService.post_to_discord(conn, test_message)
        else:
            raise Exception(f"Unsupported platform: {platform}")
            
        return True
