import hmac
import hashlib
import json
import logging
from datetime import datetime
from fastapi import APIRouter, Request, Header, HTTPException, Depends
from sqlmodel import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.database import get_session
from app.models import Repository

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhook", tags=["webhook"])

async def verify_signature(request: Request, x_hub_signature_256: str = Header(None)):
    """Verifies that the webhook payload is signed with the correct secret."""
    if not settings.GITHUB_WEBHOOK_SECRET:
        logger.warning("GITHUB_WEBHOOK_SECRET not set, skipping signature verification")
        return

    if not x_hub_signature_256:
        logger.error("Missing X-Hub-Signature-256 header")
        raise HTTPException(status_code=401, detail="Missing signature header")

    body = await request.body()
    signature = x_hub_signature_256.replace("sha256=", "")
    
    expected_signature = hmac.new(
        settings.GITHUB_WEBHOOK_SECRET.encode(),
        body,
        hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(signature, expected_signature):
        logger.error("Webhook signature verification failed")
        raise HTTPException(status_code=401, detail="Signature mismatch")

@router.post("/github")
async def github_webhook(
    request: Request,
    db: AsyncSession = Depends(get_session),
    _ = Depends(verify_signature)
):
    """
    Receives push events from GitHub webhook.
    Finds the matching monitored repository and enqueues commits for processing.
    """
    try:
        payload = await request.json()
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    event = request.headers.get("X-GitHub-Event", "push")
    
    # We only care about push events right now
    if event == "ping":
        logger.info("Received ping event from GitHub webhook")
        return {"message": "pong"}
        
    if event != "push":
        logger.info(f"Received unhandled GitHub event: {event}")
        return {"message": "ignored"}

    ref = payload.get("ref", "")
    # extract branch name e.g. "refs/heads/main" -> "main"
    branch = ref.replace("refs/heads/", "") if ref.startswith("refs/heads/") else ref

    github_repo_id = payload.get("repository", {}).get("id")
    if not github_repo_id:
        logger.error("Webhook payload missing repository ID")
        return {"message": "missing repository ID"}

    # Find the repository in our DB
    repo_res = await db.execute(
        select(Repository).where(Repository.githubRepoId == github_repo_id)
    )
    repo = repo_res.scalar_one_or_none()
    
    if not repo:
        logger.info(f"Repository with GitHub ID {github_repo_id} not found in DB. Webhook ignored.")
        return {"message": "repository not monitored"}

    if not repo.isMonitoring:
        logger.info(f"Repository {repo.fullName} monitoring is turned off. Webhook ignored.")
        return {"message": "monitoring disabled"}

    commits = payload.get("commits", [])
    logger.info(f"Received push webhook for {repo.fullName} with {len(commits)} commits on branch {branch}")

    # Access the Arq Redis pool stored in FastAPI app state
    arq_pool = getattr(request.app.state, "arq_pool", None)
    if not arq_pool:
        logger.error("Arq Redis pool not available in application state")
        raise HTTPException(status_code=500, detail="Background worker pool unavailable")

    pushed_at_str = datetime.utcnow().isoformat() + "Z"
    
    enqueued_count = 0
    for commit_data in commits:
        sha = commit_data.get("id")
        message = commit_data.get("message", "")
        author = commit_data.get("author", {})
        author_name = author.get("name", "Unknown")
        author_email = author.get("email")
        author_avatar = payload.get("sender", {}).get("avatar_url")
        url = commit_data.get("url", "")

        # Skip merge commits if needed (conventional commits typically skip these)
        if message.startswith("Merge branch") or message.startswith("Merge pull request"):
            logger.info(f"Skipping merge commit {sha[:7]}")
            continue

        # Enqueue the processing job
        logger.info(f"Enqueuing commit {sha[:7]} for processing")
        await arq_pool.enqueue_job(
            "process_commit",
            user_id=repo.userId,
            repository_id=repo.id,
            commit_sha=sha,
            commit_message=message,
            author_name=author_name,
            author_email=author_email,
            author_avatar=author_avatar,
            branch=branch,
            url=url,
            pushed_at_iso=pushed_at_str
        )
        enqueued_count += 1

    return {"message": "success", "enqueuedCommits": enqueued_count}
