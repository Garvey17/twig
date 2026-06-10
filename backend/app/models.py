from typing import Optional, List
from datetime import datetime
from sqlmodel import SQLModel, Field, Relationship, Column
from sqlalchemy import String, Text, Integer, Boolean, DateTime, ARRAY
from sqlalchemy.dialects.postgresql import ARRAY as PG_ARRAY
from cuid2 import Cuid

cuid_generator = Cuid()

# ─── Helpers ─────────────────────────────────────────────────────────────────

def cuid_factory() -> str:
    return cuid_generator.generate()

def now() -> datetime:
    return datetime.utcnow()

# ─── User ─────────────────────────────────────────────────────────────────────

class User(SQLModel, table=True):
    __tablename__ = "User"

    id: str = Field(default_factory=cuid_factory, primary_key=True)
    email: str = Field(sa_column=Column(String, unique=True, nullable=False))
    name: Optional[str] = Field(default=None)
    avatarUrl: Optional[str] = Field(default=None)
    createdAt: datetime = Field(default_factory=now, sa_column=Column(DateTime, nullable=False))
    updatedAt: datetime = Field(default_factory=now, sa_column=Column(DateTime, nullable=False))

    accounts: List["Account"] = Relationship(back_populates="user")
    repositories: List["Repository"] = Relationship(back_populates="user")
    generatedPosts: List["GeneratedPost"] = Relationship(back_populates="user")
    socialConnections: List["SocialConnection"] = Relationship(back_populates="user")

# ─── Account ──────────────────────────────────────────────────────────────────

class Account(SQLModel, table=True):
    __tablename__ = "Account"

    id: str = Field(default_factory=cuid_factory, primary_key=True)
    userId: str = Field(foreign_key="User.id", index=True)
    provider: str = Field(sa_column=Column(String, nullable=False))
    providerAccountId: str = Field(sa_column=Column(String, nullable=False))
    accessToken: Optional[str] = Field(default=None)   # encrypted
    refreshToken: Optional[str] = Field(default=None)  # encrypted
    expiresAt: Optional[int] = Field(default=None)
    scope: Optional[str] = Field(default=None)
    createdAt: datetime = Field(default_factory=now, sa_column=Column(DateTime, nullable=False))

    user: Optional[User] = Relationship(back_populates="accounts")

    class Config:
        # provider + providerAccountId must be unique together
        # (enforced in migration / at DB level)
        pass

# ─── SocialConnection ─────────────────────────────────────────────────────────

class SocialConnection(SQLModel, table=True):
    __tablename__ = "SocialConnection"

    id: str = Field(default_factory=cuid_factory, primary_key=True)
    userId: str = Field(foreign_key="User.id", index=True)
    platform: str = Field(sa_column=Column(String, nullable=False))

    # Twitter (encrypted)
    twitterAccessToken: Optional[str] = Field(default=None)
    twitterRefreshToken: Optional[str] = Field(default=None)
    twitterTokenExpiresAt: Optional[datetime] = Field(default=None)
    twitterUserId: Optional[str] = Field(default=None)
    twitterUsername: Optional[str] = Field(default=None)

    # Discord (encrypted)
    discordWebhookUrl: Optional[str] = Field(default=None)
    discordChannelName: Optional[str] = Field(default=None)
    discordServerId: Optional[str] = Field(default=None)

    isActive: bool = Field(default=True)
    connectedAt: datetime = Field(default_factory=now, sa_column=Column(DateTime, nullable=False))
    updatedAt: datetime = Field(default_factory=now, sa_column=Column(DateTime, nullable=False))

    user: Optional[User] = Relationship(back_populates="socialConnections")

# ─── Repository ───────────────────────────────────────────────────────────────

class Repository(SQLModel, table=True):
    __tablename__ = "Repository"

    id: str = Field(default_factory=cuid_factory, primary_key=True)
    userId: str = Field(foreign_key="User.id", index=True)
    githubRepoId: int = Field(sa_column=Column(Integer, nullable=False))
    owner: str
    name: str
    fullName: str
    isPrivate: bool = Field(default=False)
    defaultBranch: str = Field(default="main")
    webhookId: Optional[int] = Field(default=None)
    webhookActive: bool = Field(default=False)
    isMonitoring: bool = Field(default=True)
    autoPublish: bool = Field(default=False)
    postToTwitter: bool = Field(default=True)
    postToDiscord: bool = Field(default=True)
    tonePreset: str = Field(default="developer")
    createdAt: datetime = Field(default_factory=now, sa_column=Column(DateTime, nullable=False))
    updatedAt: datetime = Field(default_factory=now, sa_column=Column(DateTime, nullable=False))

    user: Optional[User] = Relationship(back_populates="repositories")
    commits: List["Commit"] = Relationship(back_populates="repository")

# ─── Commit ───────────────────────────────────────────────────────────────────

class Commit(SQLModel, table=True):
    __tablename__ = "Commit"

    id: str = Field(default_factory=cuid_factory, primary_key=True)
    repositoryId: str = Field(foreign_key="Repository.id", index=True)
    sha: str
    message: str
    authorName: str
    authorEmail: Optional[str] = Field(default=None)
    authorAvatar: Optional[str] = Field(default=None)
    branch: str
    url: str
    pushedAt: datetime = Field(sa_column=Column(DateTime, nullable=False))
    createdAt: datetime = Field(default_factory=now, sa_column=Column(DateTime, nullable=False))

    # Diff storage
    diffText: Optional[str] = Field(default=None, sa_column=Column(Text))
    diffFetched: bool = Field(default=False)

    # Analysis output
    changeType: Optional[str] = Field(default=None)
    summary: Optional[str] = Field(default=None, sa_column=Column(Text))
    keywords: List[str] = Field(default=[], sa_column=Column(PG_ARRAY(String), nullable=False, server_default="{}"))
    filesChanged: List[str] = Field(default=[], sa_column=Column(PG_ARRAY(String), nullable=False, server_default="{}"))

    repository: Optional[Repository] = Relationship(back_populates="commits")
    generatedPosts: List["GeneratedPost"] = Relationship(back_populates="commit")

# ─── GeneratedPost ────────────────────────────────────────────────────────────

class GeneratedPost(SQLModel, table=True):
    __tablename__ = "GeneratedPost"

    id: str = Field(default_factory=cuid_factory, primary_key=True)
    userId: str = Field(foreign_key="User.id", index=True)
    commitId: str = Field(foreign_key="Commit.id", index=True)
    platform: str
    content: str = Field(sa_column=Column(Text, nullable=False))
    status: str = Field(default="draft")
    scheduledFor: Optional[datetime] = Field(default=None)
    publishedAt: Optional[datetime] = Field(default=None)
    externalPostId: Optional[str] = Field(default=None)
    errorMessage: Optional[str] = Field(default=None)
    createdAt: datetime = Field(default_factory=now, sa_column=Column(DateTime, nullable=False))
    updatedAt: datetime = Field(default_factory=now, sa_column=Column(DateTime, nullable=False))

    user: Optional[User] = Relationship(back_populates="generatedPosts")
    commit: Optional[Commit] = Relationship(back_populates="generatedPosts")
