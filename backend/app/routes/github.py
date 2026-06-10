import logging
from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_session
from app.models import User, Repository, Account
from app.auth import get_current_user
from app.crypto import decrypt
from app.services.github_service import GitHubService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/github", tags=["github"])

class RepositoryUpdate(BaseModel):
    isMonitoring: Optional[bool] = None
    autoPublish: Optional[bool] = None
    postToTwitter: Optional[bool] = None
    postToDiscord: Optional[bool] = None
    tonePreset: Optional[str] = None

@router.get("/repos")
async def list_repos(
    refresh: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """
    Lists repositories monitored for the authenticated user.
    If 'refresh=True' or if the database is empty, fetches from GitHub API and upserts.
    """
    # 1. Fetch current repositories from local DB
    result = await db.execute(
        select(Repository).where(Repository.userId == current_user.id)
    )
    repos = list(result.scalars().all())

    # 2. If refresh is requested or local DB has no repos, sync from GitHub API
    if refresh or not repos:
        # Get access token
        acc_res = await db.execute(
            select(Account).where(
                Account.userId == current_user.id,
                Account.provider == "github"
            )
        )
        account = acc_res.scalar_one_or_none()
        
        if not account or not account.accessToken:
            raise HTTPException(status_code=400, detail="GitHub connection not found or access token missing")
            
        dec_token = decrypt(account.accessToken)
        gh_service = GitHubService(dec_token)
        
        try:
            gh_repos = await gh_service.list_user_repos()
        except Exception as e:
            logger.exception("Error listing user repos from GitHub API")
            raise HTTPException(status_code=502, detail=f"Failed to fetch from GitHub: {str(e)}")
            
        # Synchronize into DB
        existing_repos_res = await db.execute(
            select(Repository).where(Repository.userId == current_user.id)
        )
        existing_repos = {r.githubRepoId: r for r in existing_repos_res.scalars().all()}
        
        updated_repos = []
        for gr in gh_repos:
            github_repo_id = gr["id"]
            owner = gr["owner"]["login"]
            name = gr["name"]
            full_name = gr["full_name"]
            is_private = gr["private"]
            default_branch = gr.get("default_branch", "main")
            
            if github_repo_id in existing_repos:
                # Update existing repo basic details
                repo = existing_repos[github_repo_id]
                repo.owner = owner
                repo.name = name
                repo.fullName = full_name
                repo.isPrivate = is_private
                repo.defaultBranch = default_branch
                repo.updatedAt = datetime.utcnow()
                db.add(repo)
                updated_repos.append(repo)
            else:
                # Create new repo entry (monitoring disabled by default)
                new_repo = Repository(
                    userId=current_user.id,
                    githubRepoId=github_repo_id,
                    owner=owner,
                    name=name,
                    fullName=full_name,
                    isPrivate=is_private,
                    defaultBranch=default_branch,
                    isMonitoring=False,  # Don't auto-monitor new repos
                    autoPublish=False,
                    postToTwitter=True,
                    postToDiscord=True,
                    tonePreset="developer"
                )
                db.add(new_repo)
                updated_repos.append(new_repo)
                
        await db.commit()
        
        # Re-fetch complete synchronized list sorted by owner/name
        result = await db.execute(
            select(Repository).where(Repository.userId == current_user.id).order_by(Repository.fullName)
        )
        repos = list(result.scalars().all())
        
    return repos

@router.patch("/repos/{repo_id}")
async def update_repo(
    repo_id: str,
    payload: RepositoryUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """Updates settings for a specific repository."""
    result = await db.execute(
        select(Repository).where(
            Repository.id == repo_id,
            Repository.userId == current_user.id
        )
    )
    repo = result.scalar_one_or_none()
    
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
        
    update_data = payload.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(repo, key, value)
        
    repo.updatedAt = datetime.utcnow()
    db.add(repo)
    await db.commit()
    await db.refresh(repo)
    return repo

@router.post("/repos/{repo_id}/webhook")
async def create_webhook(
    repo_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """Registers a push webhook on GitHub for this repository."""
    repo_res = await db.execute(
        select(Repository).where(
            Repository.id == repo_id,
            Repository.userId == current_user.id
        )
    )
    repo = repo_res.scalar_one_or_none()
    
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
        
    if repo.webhookActive:
        return {"message": "Webhook already active", "webhookId": repo.webhookId}
        
    # Get access token
    acc_res = await db.execute(
        select(Account).where(
            Account.userId == current_user.id,
            Account.provider == "github"
        )
    )
    account = acc_res.scalar_one_or_none()
    
    if not account or not account.accessToken:
        raise HTTPException(status_code=400, detail="GitHub connection not found")
        
    dec_token = decrypt(account.accessToken)
    gh_service = GitHubService(dec_token)
    
    try:
        hook_info = await gh_service.register_webhook(repo.owner, repo.name)
        repo.webhookId = hook_info["id"]
        repo.webhookActive = True
        repo.isMonitoring = True # auto-enable monitoring
        repo.updatedAt = datetime.utcnow()
        
        db.add(repo)
        await db.commit()
        await db.refresh(repo)
        
        return {"message": "Webhook created successfully", "webhookId": repo.webhookId}
    except Exception as e:
        logger.exception(f"Failed to create webhook for repository {repo.fullName}")
        raise HTTPException(status_code=502, detail=f"Failed to register webhook on GitHub: {str(e)}")

@router.delete("/repos/{repo_id}/webhook")
async def remove_webhook(
    repo_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """Removes the push webhook on GitHub for this repository."""
    repo_res = await db.execute(
        select(Repository).where(
            Repository.id == repo_id,
            Repository.userId == current_user.id
        )
    )
    repo = repo_res.scalar_one_or_none()
    
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
        
    if not repo.webhookActive or not repo.webhookId:
        return {"message": "Webhook not active or already deleted"}
        
    # Get access token
    acc_res = await db.execute(
        select(Account).where(
            Account.userId == current_user.id,
            Account.provider == "github"
        )
    )
    account = acc_res.scalar_one_or_none()
    
    if not account or not account.accessToken:
        raise HTTPException(status_code=400, detail="GitHub connection not found")
        
    dec_token = decrypt(account.accessToken)
    gh_service = GitHubService(dec_token)
    
    try:
        success = await gh_service.delete_webhook(repo.owner, repo.name, repo.webhookId)
        
        repo.webhookId = None
        repo.webhookActive = False
        repo.isMonitoring = False
        repo.updatedAt = datetime.utcnow()
        
        db.add(repo)
        await db.commit()
        
        return {"message": "Webhook deleted successfully", "success": success}
    except Exception as e:
        logger.exception(f"Failed to delete webhook for repository {repo.fullName}")
        raise HTTPException(status_code=502, detail=f"Failed to delete webhook on GitHub: {str(e)}")
