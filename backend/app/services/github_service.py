import logging
from typing import List, Dict, Any, Optional
import httpx
from app.config import settings

logger = logging.getLogger(__name__)

class GitHubService:
    def __init__(self, access_token: str):
        self.access_token = access_token
        self.headers = {
            "Authorization": f"token {access_token}",
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "Twig-Autonomous-Developer-Marketing"
        }

    async def list_user_repos(self) -> List[Dict[str, Any]]:
        """List all accessible repositories for the authenticated user."""
        repos = []
        page = 1
        per_page = 100
        
        async with httpx.AsyncClient() as client:
            while True:
                url = f"https://api.github.com/user/repos?page={page}&per_page={per_page}&sort=updated"
                logger.info(f"Fetching GitHub repos page {page}")
                response = await client.get(url, headers=self.headers)
                
                if response.status_code != 200:
                    logger.error(f"Failed to fetch GitHub repos: {response.text}")
                    raise Exception(f"GitHub API Error: {response.status_code} - {response.text}")
                
                data = response.json()
                if not data:
                    break
                
                repos.extend(data)
                if len(data) < per_page:
                    break
                page += 1
                
        return repos

    async def register_webhook(self, owner: str, repo: str) -> Dict[str, Any]:
        """Register a push event webhook on the specified repository."""
        webhook_url = f"{settings.BACKEND_URL}/webhook/github"
        if settings.WEBHOOK_DELIVERY_URL:
            webhook_url = f"{settings.WEBHOOK_DELIVERY_URL}/webhook/github"

        payload = {
            "name": "web",
            "active": True,
            "events": ["push"],
            "config": {
                "url": webhook_url,
                "content_type": "json",
                "secret": settings.GITHUB_WEBHOOK_SECRET
            }
        }
        
        url = f"https://api.github.com/repos/{owner}/{repo}/hooks"
        async with httpx.AsyncClient() as client:
            logger.info(f"Creating webhook on {owner}/{repo} pointing to {webhook_url}")
            response = await client.post(url, headers=self.headers, json=payload)
            
            if response.status_code not in (200, 201):
                logger.error(f"Failed to register webhook: {response.text}")
                raise Exception(f"GitHub Webhook Error: {response.status_code} - {response.text}")
                
            return response.json()

    async def delete_webhook(self, owner: str, repo: str, webhook_id: int) -> bool:
        """Delete a webhook from the specified repository."""
        url = f"https://api.github.com/repos/{owner}/{repo}/hooks/{webhook_id}"
        async with httpx.AsyncClient() as client:
            logger.info(f"Deleting webhook {webhook_id} from {owner}/{repo}")
            response = await client.delete(url, headers=self.headers)
            
            if response.status_code not in (200, 204):
                logger.warning(f"Failed to delete webhook {webhook_id}: {response.text}")
                return False
                
            return True

    async def fetch_commit_diff(self, owner: str, repo: str, sha: str) -> str:
        """Fetch the unified diff of a commit from GitHub."""
        url = f"https://api.github.com/repos/{owner}/{repo}/commits/{sha}"
        diff_headers = {
            **self.headers,
            "Accept": "application/vnd.github.diff"
        }
        
        async with httpx.AsyncClient() as client:
            logger.info(f"Fetching diff for commit {sha} in {owner}/{repo}")
            response = await client.get(url, headers=diff_headers)
            
            if response.status_code != 200:
                logger.error(f"Failed to fetch commit diff: {response.text}")
                raise Exception(f"GitHub Diff API Error: {response.status_code} - {response.text}")
                
            return response.text
