# twig — Getting Started

Autonomous developer marketing agent. Monitors GitHub push events → analyzes diffs with Claude AI → publishes social posts to Twitter/X and Discord.

## Prerequisites

- Node.js ≥ 20
- PostgreSQL (running locally or remote)
- Redis (running locally or remote)
- Accounts: GitHub OAuth App, Google OAuth App, Twitter Developer App, Discord App, Anthropic API key

## 1. Environment Setup

```bash
# At the repo root
cp .env.example .env
```

Fill in **all** values in `.env`. Key secrets to generate:

```bash
openssl rand -hex 32      # → ENCRYPTION_KEY (must be exactly 64 hex chars)
openssl rand -base64 32   # → NEXTAUTH_SECRET
openssl rand -hex 32      # → GITHUB_WEBHOOK_SECRET
```

## 2. Database Setup

```bash
# From repo root — runs migrations against DATABASE_URL
npm run db:migrate

# Optional: open Prisma Studio to inspect data
npm run db:studio
```

## 3. Start the Backend

```bash
# From repo root
npm run dev        # Fastify on :3001 (tsx watch — hot reload)
```

## 4. Start the Frontend

```bash
cd frontend
npm run dev        # Next.js on :3000
```

## 5. Local Webhook Testing (ngrok)

GitHub can't reach `localhost:3001` — use ngrok to expose it:

```bash
ngrok http 3001
# Copy the https URL → set WEBHOOK_DELIVERY_URL in .env
```

## Architecture

```
Next.js Frontend (:3000)
  - NextAuth.js v5 session (JWT, GitHub + Google OAuth)
  - next.config.mjs beforeFiles rewrites → Fastify for all /api/* calls
        │
        ▼
Fastify Backend (:3001)
  - /webhook/github   → push event handler (HMAC verified)
  - /api/github/*     → repo management (per-user Octokit)
  - /api/posts/*      → post approval queue
  - /api/social/*     → Twitter/Discord OAuth + posting
  - /api/user/*       → profile + stats
  - /api/commits/*    → commit history
        │                       │
   PostgreSQL              Redis + BullMQ
   (Prisma ORM)            commit-processing queue
                                │
                            Pipeline Worker
                            1. Fetch diff (Octokit)
                            2. Parse diff (diffParser)
                            3. Analyze (commitAnalyzer)
                            4. Generate posts (Claude AI)
                            5. Auto-publish if configured
```

## Route Reference

| Method | Route | Auth | Description |
|--------|-------|------|-------------|
| POST | `/webhook/github` | HMAC | GitHub push event receiver |
| GET | `/api/user/me` | ✅ | Profile + connections |
| GET | `/api/user/stats` | ✅ | Dashboard counts |
| GET | `/api/github/repos` | ✅ | List repos + monitoring status |
| POST | `/api/github/repos` | ✅ | Start monitoring a repo |
| PATCH | `/api/github/repos/:id` | ✅ | Update repo settings |
| DELETE | `/api/github/repos/:id` | ✅ | Stop monitoring |
| GET | `/api/commits` | ✅ | Commit history |
| GET | `/api/commits/:id` | ✅ | Single commit + posts |
| GET | `/api/posts` | ✅ | Post queue (filterable) |
| PATCH | `/api/posts/:id` | ✅ | Edit content or status |
| POST | `/api/posts/:id/publish` | ✅ | Manually publish |
| DELETE | `/api/posts/:id` | ✅ | Archive post |
| GET | `/api/social/twitter/connect` | ✅ | Start Twitter PKCE OAuth |
| GET | `/api/social/twitter/callback` | — | Twitter OAuth callback |
| DELETE | `/api/social/twitter/disconnect` | ✅ | Revoke Twitter |
| POST | `/api/social/twitter/test` | ✅ | Send test tweet |
| GET | `/api/social/discord/connect` | ✅ | Start Discord OAuth |
| GET | `/api/social/discord/callback` | — | Discord OAuth callback |
| DELETE | `/api/social/discord/disconnect` | ✅ | Remove Discord webhook |
| POST | `/api/social/discord/test` | ✅ | Send test Discord message |
| GET | `/health` | — | Health check |

## Scripts

| Script | Description |
|--------|-------------|
| `npm run dev` | Start backend with hot reload |
| `npm run build` | Compile TypeScript to `dist/` |
| `npm run db:migrate` | Run Prisma migrations |
| `npm run db:push` | Push schema without migrations |
| `npm run db:studio` | Open Prisma Studio |
| `npm run db:generate` | Regenerate Prisma client |
