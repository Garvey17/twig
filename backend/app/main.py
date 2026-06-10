import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import arq
from app.config import settings
from app.database import init_db
from app import auth
from app.routes import webhook, github, posts, user, commits, social

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifecycle manager for the FastAPI application."""
    logger.info("Initializing Twig Backend Services...")
    
    # 1. Initialize Database Tables
    try:
        await init_db()
        logger.info("PostgreSQL database tables initialized/verified successfully.")
    except Exception as e:
        logger.critical(f"Failed to connect to PostgreSQL or initialize database: {e}")
        raise e

    # 2. Initialize Arq Redis Pool
    try:
        logger.info(f"Connecting to Redis for Arq worker at {settings.REDIS_URL}...")
        app.state.arq_pool = await arq.create_pool(
            arq.connections.RedisSettings.from_dsn(settings.REDIS_URL)
        )
        logger.info("Arq Redis queue connection pool established successfully.")
    except Exception as e:
        logger.warning(
            f"Failed to connect to Redis. Background processing queue will not function! "
            f"Error: {e}"
        )
        app.state.arq_pool = None

    yield
    
    # 3. Clean up on shutdown
    logger.info("Stopping Twig Backend Services...")
    if app.state.arq_pool:
        await app.state.arq_pool.close()
        logger.info("Arq Redis queue connection pool closed.")

app = FastAPI(
    title="Twig Autonomous Developer Marketing API",
    description="FastAPI-driven backend managing repository monitoring, commit analysis, and social media posting workflows.",
    version="1.0.0",
    lifespan=lifespan
)

# CORS Configuration
# Standard CORS to allow localhost development (FastAPI on 3001, Next.js on 3000)
origins = [
    settings.NEXTAUTH_URL,
    "http://localhost:3000",
    "http://127.0.0.1:3000"
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include Routers
app.include_router(auth.router)
app.include_router(webhook.router)
app.include_router(github.router)
app.include_router(posts.router)
app.include_router(user.router)
app.include_router(commits.router)
app.include_router(social.router)

@app.get("/")
async def root():
    """Simple API check endpoint."""
    return {
        "status": "online",
        "service": "Twig Autonomous Developer Marketing API",
        "version": "1.0.0"
    }
