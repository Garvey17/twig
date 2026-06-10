import logging
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.database import get_session
from app.models import User, Commit, Repository, GeneratedPost
from app.auth import get_current_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/commits", tags=["commits"])

@router.get("")
async def list_commits(
    repositoryId: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """Lists all processed commits across user's monitored repositories."""
    # Find all repos owned by user
    repos_res = await db.execute(
        select(Repository.id).where(Repository.userId == current_user.id)
    )
    repo_ids = list(repos_res.scalars().all())
    
    if not repo_ids:
        return []
        
    statement = select(Commit).where(Commit.repositoryId.in_(repo_ids))
    
    if repositoryId:
        if repositoryId not in repo_ids:
            raise HTTPException(status_code=403, detail="Access denied to repository")
        statement = statement.where(Commit.repositoryId == repositoryId)
        
    # Eager load the repository details
    statement = statement.options(selectinload(Commit.repository))
    statement = statement.order_by(Commit.pushedAt.desc())
    
    result = await db.execute(statement)
    commits = result.scalars().all()
    
    # Format for frontend consumption
    formatted_commits = []
    for c in commits:
        formatted_commits.append({
            "id": c.id,
            "repositoryId": c.repositoryId,
            "sha": c.sha,
            "shaShort": c.sha[:7] if c.sha else "unknown",
            "message": c.message,
            "authorName": c.authorName,
            "authorEmail": c.authorEmail,
            "authorAvatar": c.authorAvatar,
            "branch": c.branch,
            "url": c.url,
            "pushedAt": c.pushedAt.isoformat() + "Z",
            "createdAt": c.createdAt.isoformat() + "Z",
            "changeType": c.changeType,
            "summary": c.summary,
            "keywords": c.keywords,
            "filesChanged": c.filesChanged,
            "repoName": c.repository.fullName if c.repository else "Unknown"
        })
        
    return formatted_commits

@router.get("/{commit_id}")
async def get_commit(
    commit_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """Fetches details of a specific commit along with its generated posts."""
    # 1. Fetch commit and repository
    commit_statement = (
        select(Commit)
        .where(Commit.id == commit_id)
        .options(selectinload(Commit.repository))
    )
    commit_res = await db.execute(commit_statement)
    commit = commit_res.scalar_one_or_none()
    
    if not commit:
        raise HTTPException(status_code=404, detail="Commit not found")
        
    # Verify owner
    if not commit.repository or commit.repository.userId != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied to commit")
        
    # 2. Fetch associated generated posts
    posts_res = await db.execute(
        select(GeneratedPost).where(GeneratedPost.commitId == commit_id)
    )
    posts = posts_res.scalars().all()
    
    # Format generated posts
    formatted_posts = []
    for p in posts:
        formatted_posts.append({
            "id": p.id,
            "platform": p.platform,
            "content": p.content,
            "status": p.status,
            "publishedAt": p.publishedAt.isoformat() + "Z" if p.publishedAt else None,
            "externalPostId": p.externalPostId,
            "errorMessage": p.errorMessage
        })

    return {
        "id": commit.id,
        "repositoryId": commit.repositoryId,
        "repoName": commit.repository.fullName if commit.repository else "Unknown",
        "sha": commit.sha,
        "shaShort": commit.sha[:7] if commit.sha else "unknown",
        "message": commit.message,
        "authorName": commit.authorName,
        "authorEmail": commit.authorEmail,
        "authorAvatar": commit.authorAvatar,
        "branch": commit.branch,
        "url": commit.url,
        "pushedAt": commit.pushedAt.isoformat() + "Z",
        "changeType": commit.changeType,
        "summary": commit.summary,
        "keywords": commit.keywords,
        "filesChanged": commit.filesChanged,
        "diffText": commit.diffText,
        "generatedPosts": formatted_posts
    }
