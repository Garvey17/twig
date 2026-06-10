import logging
from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_session
from app.models import User, Repository, Commit, GeneratedPost, SocialConnection, Account
from app.auth import get_current_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/user", tags=["user"])

@router.get("/me")
async def get_me(current_user: User = Depends(get_current_user)):
    """Returns the profile of the current logged-in user."""
    return {
        "id": current_user.id,
        "email": current_user.email,
        "name": current_user.name,
        "avatarUrl": current_user.avatarUrl,
        "createdAt": current_user.createdAt.isoformat() + "Z"
    }

@router.get("/stats")
async def get_stats(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """Calculates statistics for the user's dashboard."""
    # 1. Active monitors count
    monitors_res = await db.execute(
        select(func.count(Repository.id)).where(
            Repository.userId == current_user.id,
            Repository.isMonitoring == True
        )
    )
    active_monitors = monitors_res.scalar() or 0

    # 2. Commits processed count
    # Join Commit on Repository owned by User
    commits_res = await db.execute(
        select(func.count(Commit.id))
        .join(Repository, Commit.repositoryId == Repository.id)
        .where(Repository.userId == current_user.id)
    )
    commits_processed = commits_res.scalar() or 0

    # 3. Posts published count
    posts_res = await db.execute(
        select(func.count(GeneratedPost.id)).where(
            GeneratedPost.userId == current_user.id,
            GeneratedPost.status == "published"
        )
    )
    posts_published = posts_res.scalar() or 0

    # 4. Social accounts connected list
    social_res = await db.execute(
        select(SocialConnection.platform).where(
            SocialConnection.userId == current_user.id,
            SocialConnection.isActive == True
        )
    )
    social_platforms = list(social_res.scalars().all())

    return {
        "activeMonitors": active_monitors,
        "commitsProcessed": commits_processed,
        "postsPublished": posts_published,
        "socialAccountsConnected": social_platforms
    }

@router.delete("/account")
async def delete_account(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """Permanently deletes the user's account and all associated data."""
    try:
        logger.info(f"Deleting user account {current_user.id} ({current_user.email})")
        
        # 1. Fetch user's repositories
        repo_res = await db.execute(
            select(Repository).where(Repository.userId == current_user.id)
        )
        repos = repo_res.scalars().all()
        repo_ids = [r.id for r in repos]
        
        # 2. Delete all related GeneratedPosts
        await db.execute(
            select(GeneratedPost).where(GeneratedPost.userId == current_user.id)
        )
        # SQLAlchemy handles deletions, but we execute direct deletes for safety
        for post_res in await db.execute(select(GeneratedPost).where(GeneratedPost.userId == current_user.id)):
            await db.delete(post_res[0])
            
        # 3. Delete all Commits for user's repositories
        if repo_ids:
            for commit_res in await db.execute(select(Commit).where(Commit.repositoryId.in_(repo_ids))):
                await db.delete(commit_res[0])
                
        # 4. Delete all Repositories
        for r in repos:
            await db.delete(r)
            
        # 5. Delete SocialConnections and Accounts
        for sc_res in await db.execute(select(SocialConnection).where(SocialConnection.userId == current_user.id)):
            await db.delete(sc_res[0])
            
        for acc_res in await db.execute(select(Account).where(Account.userId == current_user.id)):
            await db.delete(acc_res[0])
            
        # 6. Delete the User record itself
        await db.delete(current_user)
        
        await db.commit()
        logger.info("Account deletion completed successfully")
        return {"message": "Account deleted successfully", "success": True}
        
    except Exception as e:
        logger.exception("Error deleting user account")
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to delete account: {str(e)}")
