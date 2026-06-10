import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env file from the root directory
root_dir = Path(__file__).resolve().parent.parent.parent
load_dotenv(root_dir / ".env")

class Settings:
    _raw_db_url = os.getenv("DATABASE_URL", "")
    if not _raw_db_url or "PostgreSQL connection" in _raw_db_url or not (_raw_db_url.startswith("postgresql://") or _raw_db_url.startswith("postgres://")):
        DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/twig"
    else:
        DATABASE_URL = _raw_db_url

    _raw_redis_url = os.getenv("REDIS_URL", "")
    if not _raw_redis_url or "Redis connection" in _raw_redis_url or not _raw_redis_url.startswith("redis://"):
        REDIS_URL = "redis://localhost:6379"
    else:
        REDIS_URL = _raw_redis_url

    # AES Encryption key must be exactly 32 bytes (64 hex characters)
    _raw_enc_key = os.getenv("ENCRYPTION_KEY", "")
    if not _raw_enc_key or len(_raw_enc_key) != 64:
        # Default development key
        ENCRYPTION_KEY = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
    else:
        ENCRYPTION_KEY = _raw_enc_key

    # Session signing secret
    _raw_auth_secret = os.getenv("NEXTAUTH_SECRET", "")
    if not _raw_auth_secret:
        NEXTAUTH_SECRET = "twig-secret-12345678901234567890-super-secret-key-change-in-prod"
    else:
        NEXTAUTH_SECRET = _raw_auth_secret

    NEXTAUTH_URL: str = os.getenv("NEXTAUTH_URL", "http://localhost:3000")
    BACKEND_URL: str = os.getenv("BACKEND_URL", "http://localhost:3001")
    PORT: int = int(os.getenv("PORT", "3001"))
    
    # GitHub OAuth
    GITHUB_CLIENT_ID: str = os.getenv("GITHUB_CLIENT_ID", "")
    GITHUB_CLIENT_SECRET: str = os.getenv("GITHUB_CLIENT_SECRET", "")
    GITHUB_WEBHOOK_SECRET: str = os.getenv("GITHUB_WEBHOOK_SECRET", "")
    WEBHOOK_DELIVERY_URL: str = os.getenv("WEBHOOK_DELIVERY_URL", "")
    
    # Google OAuth
    GOOGLE_CLIENT_ID: str = os.getenv("GOOGLE_CLIENT_ID", "")
    GOOGLE_CLIENT_SECRET: str = os.getenv("GOOGLE_CLIENT_SECRET", "")
    
    # Twitter
    TWITTER_CLIENT_ID: str = os.getenv("TWITTER_CLIENT_ID", "")
    TWITTER_CLIENT_SECRET: str = os.getenv("TWITTER_CLIENT_SECRET", "")
    TWITTER_CALLBACK_URL: str = os.getenv("TWITTER_CALLBACK_URL", "http://localhost:3001/api/social/twitter/callback")
    
    # Discord
    DISCORD_CLIENT_ID: str = os.getenv("DISCORD_CLIENT_ID", "")
    DISCORD_CLIENT_SECRET: str = os.getenv("DISCORD_CLIENT_SECRET", "")
    DISCORD_CALLBACK_URL: str = os.getenv("DISCORD_CALLBACK_URL", "http://localhost:3001/api/social/discord/callback")
    
    # Anthropic
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
    
    DRY_RUN: bool = os.getenv("DRY_RUN", "false").lower() == "true" or not ANTHROPIC_API_KEY

settings = Settings()
