import logging
from typing import Optional, List
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.database import get_session
from app.models import User, GeneratedPost, Commit, Repository
from app.auth import get_current_user
from app.services.social_service import SocialService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/posts", tags=["posts"])

class PostUpdate(BaseModel):
    content: Optional[str] = None
    status: Optional[str] = None

@router.get("")
async def list_posts(
    status: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """Lists generated posts for the current user, optionally filtered by status."""
    statement = select(GeneratedPost).where(GeneratedPost.userId == current_user.id)
    if status:
        statement = statement.where(GeneratedPost.status == status.lower())
    
    # Order by createdAt descending so newest show first
    statement = statement.order_by(GeneratedPost.createdAt.desc())
    
    # Eagerly load commit and repo relations for UI display
    statement = statement.options(
        selectinload(GeneratedPost.commit).selectinload(Commit.repository)
    )
    
    result = await db.execute(statement)
    posts = result.scalars().all()
    
    # Format a friendly response payload that matches what frontend page expects
    formatted_posts = []
    for post in posts:
        repo_name = "Unknown Repository"
        sha_short = "unknown"
        commit_msg = "Unknown Commit"
        
        if post.commit:
            sha_short = post.commit.sha[:7] if post.commit.sha else "unknown"
            commit_msg = post.commit.message
            if post.commit.repository:
                repo_name = post.commit.repository.fullName
                
        formatted_posts.append({
            "id": post.id,
            "userId": post.userId,
            "commitId": post.commitId,
            "platform": post.platform,
            "content": post.content,
            "status": post.status,
            "scheduledFor": post.scheduledFor.isoformat() + "Z" if post.scheduledFor else None,
            "publishedAt": post.publishedAt.isoformat() + "Z" if post.publishedAt else None,
            "externalPostId": post.externalPostId,
            "errorMessage": post.errorMessage,
            "createdAt": post.createdAt.isoformat() + "Z",
            "updatedAt": post.updatedAt.isoformat() + "Z",
            "repoName": repo_name,
            "shaShort": sha_short,
            "commitMessage": commit_msg
        })
        
    return formatted_posts

@router.patch("/{post_id}")
async def update_post(
    post_id: str,
    payload: PostUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """Updates a generated post's draft content or status."""
    result = await db.execute(
        select(GeneratedPost).where(
            GeneratedPost.id == post_id,
            GeneratedPost.userId == current_user.id
        )
    )
    post = result.scalar_one_or_none()
    
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
        
    if post.status == "published":
        raise HTTPException(status_code=400, detail="Cannot edit a post that has already been published")
        
    update_data = payload.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(post, key, value)
        
    post.updatedAt = datetime.utcnow()
    db.add(post)
    await db.commit()
    await db.refresh(post)
    return post

@router.post("/{post_id}/publish")
async def publish_post(
    post_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """Triggers manual, immediate publication of a draft post."""
    result = await db.execute(
        select(GeneratedPost).where(
            GeneratedPost.id == post_id,
            GeneratedPost.userId == current_user.id
        )
    )
    post = result.scalar_one_or_none()
    
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
        
    if post.status == "published":
        return {"message": "Post is already published", "post": post}
        
    try:
        updated_post = await SocialService.publish_post(db, post.id)
        if updated_post.status == "failed":
            raise HTTPException(status_code=502, detail=updated_post.errorMessage or "Failed to publish post")
        return updated_post
    except Exception as e:
        logger.exception(f"Error publishing post {post_id}")
        raise HTTPException(status_code=500, detail=str(e))

@router.delete("/{post_id}")
async def delete_post(
    post_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """Deletes a generated post draft."""
    result = await db.execute(
        select(GeneratedPost).where(
            GeneratedPost.id == post_id,
            GeneratedPost.userId == current_user.id
        )
    )
    post = result.scalar_one_or_none()
    
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
        
    if post.status == "published":
        raise HTTPException(status_code=400, detail="Cannot delete a post that has already been published")
        
    await db.delete(post)
    await db.commit()
    return {"message": "Post deleted successfully", "success": True}
