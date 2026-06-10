import logging
from datetime import datetime
from typing import Optional
from arq.connections import RedisSettings
from sqlmodel import select
from app.config import settings
from app.database import async_session
from app.models import User, Account, Repository, Commit, GeneratedPost
from app.crypto import decrypt
from app.services.github_service import GitHubService
from app.services.social_service import SocialService
from app.pipeline.diff_parser import DiffParser
from app.pipeline.commit_analyzer import CommitAnalyzer
from app.pipeline.content_generator import ContentGenerator

logger = logging.getLogger(__name__)

async def startup(ctx):
    logger.info("Starting Arq worker pipeline...")

async def shutdown(ctx):
    logger.info("Shutting down Arq worker pipeline...")

async def process_commit(
    ctx,
    user_id: str,
    repository_id: str,
    commit_sha: str,
    commit_message: str,
    author_name: str,
    author_email: Optional[str],
    author_avatar: Optional[str],
    branch: str,
    url: str,
    pushed_at_iso: str
):
    """
    Background worker task to process a newly pushed commit:
    1. Fetches unified diff from GitHub
    2. Parses diff to count additions, deletions, files
    3. Analyzes changes to determine changeType and keywords
    4. Generates social media post drafts using Claude (Anthropic API)
    5. Publishes immediately if autoPublish is active
    """
    logger.info(f"Processing commit {commit_sha} for repo {repository_id} and user {user_id}")
    pushed_at = datetime.fromisoformat(pushed_at_iso.replace("Z", "+00:00"))
    
    async with async_session() as db:
        # 1. Fetch Repository and User Settings
        repo_res = await db.execute(
            select(Repository).where(Repository.id == repository_id)
        )
        repo = repo_res.scalar_one_or_none()
        
        if not repo:
            logger.error(f"Repository {repository_id} not found")
            return
            
        if not repo.isMonitoring:
            logger.info(f"Monitoring is disabled for repository {repo.fullName}. Skipping.")
            return

        # Fetch primary user account for GitHub access token
        acc_res = await db.execute(
            select(Account).where(
                Account.userId == user_id,
                Account.provider == "github"
            )
        )
        account = acc_res.scalar_one_or_none()
        
        if not account or not account.accessToken:
            logger.error(f"No GitHub account access token found for user {user_id}")
            return
            
        dec_token = decrypt(account.accessToken)
        gh_service = GitHubService(dec_token)

        # 2. Check if Commit already exists to avoid duplication
        commit_res = await db.execute(
            select(Commit).where(
                Commit.repositoryId == repository_id,
                Commit.sha == commit_sha
            )
        )
        db_commit = commit_res.scalar_one_or_none()
        
        if db_commit:
            logger.warning(f"Commit {commit_sha} already processed. Skipping.")
            return
            
        db_commit = Commit(
            repositoryId=repository_id,
            sha=commit_sha,
            message=commit_message,
            authorName=author_name,
            authorEmail=author_email,
            authorAvatar=author_avatar,
            branch=branch,
            url=url,
            pushedAt=pushed_at,
            diffFetched=False
        )
        db.add(db_commit)
        await db.flush()  # get db_commit.id

        # 3. Fetch Unified Diff from GitHub
        diff_text = ""
        try:
            diff_text = await gh_service.fetch_commit_diff(repo.owner, repo.name, commit_sha)
            db_commit.diffText = diff_text
            db_commit.diffFetched = True
        except Exception as e:
            logger.exception(f"Error fetching diff for commit {commit_sha}")
            # Keep processing without diff if it fails
            diff_text = ""

        # 4. Parse Diff
        parsed_diff = DiffParser.parse_diff(diff_text)
        
        # 5. Analyze Commit
        analysis = CommitAnalyzer.analyze_commit(commit_message, parsed_diff)
        
        db_commit.changeType = analysis["changeType"]
        db_commit.summary = analysis["summary"]
        db_commit.keywords = analysis["keywords"]
        db_commit.filesChanged = analysis["filesChanged"]
        
        db.add(db_commit)
        await db.flush()
        
        # 6. Generate Draft Posts
        posts_to_publish = []
        
        # Determine platforms
        platforms = []
        if repo.postToTwitter:
            platforms.append("twitter")
        if repo.postToDiscord:
            platforms.append("discord")
            
        for platform in platforms:
            try:
                logger.info(f"Drafting post for platform: {platform}")
                post_content = await ContentGenerator.generate_post(
                    message=commit_message,
                    diff_text=diff_text,
                    change_type=analysis["changeType"],
                    keywords=analysis["keywords"],
                    tone_preset=repo.tonePreset,
                    platform=platform
                )
                
                draft = GeneratedPost(
                    userId=user_id,
                    commitId=db_commit.id,
                    platform=platform,
                    content=post_content,
                    status="draft"
                )
                db.add(draft)
                await db.flush()
                
                if repo.autoPublish:
                    posts_to_publish.append(draft.id)
                    
            except Exception as e:
                logger.exception(f"Failed to generate post for {platform}")

        await db.commit()
        
        # 7. Auto-Publish if Enabled
        if repo.autoPublish and posts_to_publish:
            logger.info(f"Auto-publish enabled. Publishing {len(posts_to_publish)} posts immediately.")
            for post_id in posts_to_publish:
                try:
                    await SocialService.publish_post(db, post_id)
                except Exception as e:
                    logger.exception(f"Auto-publish failed for post {post_id}")
                    
        logger.info(f"Finished processing commit {commit_sha} successfully.")

class WorkerSettings:
    functions = [process_commit]
    redis_settings = RedisSettings.from_dsn(settings.REDIS_URL)
    on_startup = startup
    on_shutdown = shutdown
