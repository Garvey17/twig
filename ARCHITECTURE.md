# ShipLog AI — Technical Architecture & Specifications

This document outlines the technical architecture, core modules, and key functions of the **ShipLog AI** backend. 

The system is an event-driven architecture designed to ingest GitHub push events, analyze the raw code diffs, run an AI workflow (LangGraph) to generate developer-friendly social updates, and publish them via BullMQ job queues.

---

## 1. System Flow & Architecture

1. **Ingestion**: A GitHub webhook sends a `push` event. The server verifies the HMAC-SHA256 signature and stores the basic commit metadata in the database.
2. **Analysis Queue**: A BullMQ job is enqueued to process the commit asynchronously.
3. **Diff Retrieval**: The worker fetches the raw code diff from the GitHub API using an Octokit client.
4. **Parsing**: The diff is parsed into structured chunks. Files are classified by importance (e.g., API routes are high priority; config files are low priority).
5. **AI Orchestration (LangGraph)**:
    - **Heuristic Analysis**: Detects the change type (feature, fix, refactor, etc.) and extracts technology keywords.
    - **Technical Summary**: A LangChain model writes a concise, technical explanation of the change.
    - **Parallel Content Generation**: The technical summary is fed into parallel prompts to write a Twitter/X post (indie-hacker tone, ≤280 chars) and a Discord dev-log update.
6. **Approval & Publishing**: Generated content is saved in a "pending" state. Once approved via the REST API, a publish job is queued to post the content to the designated platform.

---

## 2. Core Modules & Functions

### `src/server.ts` (Fastify Server)
The main HTTP server handling incoming webhooks and REST endpoints.
- `GET /health` — Health check endpoint.
- `GET /api/content` — Lists generated content waiting for manual approval.
- `POST /api/content/:id/approve` — Marks content as approved and enqueues a `publish` BullMQ job.
- `POST /api/content/:id/reject` — Rejects the content, preventing it from being posted.
- `startAllWorkers()` — Bootstraps the BullMQ background processors on server start.

### `src/github/webhook.ts` (GitHub Ingestion)
- `verifyWebhookSignature(payload, signatureHeader)` — Cryptographically validates the `X-Hub-Signature-256` header against the raw request body.
- `POST /webhook/github` — The main webhook route. Upserts the `repositories` and `commits` records, then enqueues a `commit-analysis` job.

### `src/github/github.service.ts` (GitHub API)
- `fetchCommitDiff(owner, repo, sha)` — Uses Octokit to GET the commit with the `application/vnd.github.v3.diff` header, returning plain text instead of JSON.
- `retrieveAndStoreDiff(...)` — An idempotent wrapper that fetches the diff and saves it to the `commit_diffs` table.

### `src/diff/diffParser.ts` (Diff Parsing)
- `parseDiff(rawDiff)` — Parses a unified git diff into a structured object containing per-file additions, deletions, and specific code chunks.
- `classifyFilePriority(filePath)` — Uses Regex patterns to score files as `high`, `medium`, or `low` priority for AI analysis.
- `extractSignificantCode(parsedDiff)` — Filters out low-priority files to output a concentrated code snippet for the LLM prompt context window.

### `src/analysis/commitAnalyzer.ts` (Heuristic Analysis)
- `detectChangeType(message, files)` — Returns `feature`, `fix`, `refactor`, `chore`, `docs`, or `test` based on terminology heuristics and diff size ratios.
- `extractKeywords(message, files, codeSnippet)` — Scans paths and code for known technologies (e.g., Stripe, Postgres, React).
- `analyzeCommit(...)` — The main orchestrator that combines heuristics into a `CommitSummaryResult` and stores it to the `commit_summaries` table.

### `src/ai/summaryGenerator.ts` & `src/ai/*Generator.ts` (LangChain AI)
- `generateTechSummary(...)` — Takes the heuristic output + raw diff snippet and prompts OpenAI for a 2-4 sentence dense technical paragraph explaining the feature.
- `generateTweet(...)` — Uses `FewShotChatMessagePromptTemplate` with examples to transform the technical summary into a snappy, authentic indie-hacker tweet under 280 characters.
- `generateDiscordUpdate(...)` — Prompts OpenAI for a markdown-friendly community Discord message with emoji headers and bullet points.

### `src/workflow/langgraphWorkflow.ts` (LangGraph AI Pipeline)
Defines the `StateGraph` that orchestras the analysis phase.
- **Nodes**: `diffAnalyzerNode`, `featureSummaryNode`, `tweetGeneratorNode`, `discordGeneratorNode`, `platformRouterNode`.
- **Workflow**: 
  1. Runs heuristic analysis.
  2. Runs LLM technical summary.
  3. *Conditional Edge*: Only proceeds to final step if previous tasks succeeded.
  4. Runs Tweet and Discord generation in parallel.
  5. Saves results to the database.

### `src/queue/jobProcessor.ts` (BullMQ Workers)
- `startCommitAnalysisWorker()` — Main background processor. Consumes `commit-analysis` jobs, manages progress (10% to 100%), and drives the LangGraph pipeline.
- `startPublishWorker()` — Consumes `publish` jobs. Sets the DB row to `published` and invokes the platform publisher interface. Contains `DRY_RUN` safety checks.

### `src/publisher/` (Social Media Publishers)
- `Publisher` — Interface requiring a `publish(content, metadata)` method.
- `TwitterPublisher` — Uses OAuth 1.0a and `twitter-api-v2` to post tweets dynamically. Enforces character bounds before sending.
- `DiscordPublisher` — Wraps content into a Discord-friendly embed structure and posts asynchronously via Discord Webhooks.
- `getPublisher(platform)` — Factory pattern resolving string keys (`twitter` | `discord`) to concrete implementation classes.

---

## 3. Database Schema (Drizzle ORM)

Located in `src/db/schema.ts`, running on **PostgreSQL 16**.

| Table | Description |
|-------|-------------|
| `users` | Dev platform users. |
| `repositories` | Tracked GitHub repositories (1-to-many from users). |
| `commits` | Stores the push event metadata, hash, and author. |
| `commit_diffs` | Holds the raw, unified git diff string. |
| `commit_summaries` | Stores the parsed heuristics (change type, keywords). |
| `generated_content` | The raw text output from the AI models (pending state). |
| `posts` | The finalized post status, mapped to an external platform ID. |
| `social_accounts` | User Oauth tokens and webhook configurations. |

## 4. Observability

- **Pino**: High-performance structured logging outputs JSON in production, and pretty-printed logs locally.
- **LangSmith**: Native tracing is embedded within the LangChain/LangGraph sequences. If `LANGCHAIN_TRACING_V2=true`, all prompt inputs, latency, and LLM output tokens are tracked automatically.
