# AI Knowledge Assistant

Build a searchable personal library and ask questions about its contents.
The app retrieves relevant passages and asks Groq to answer with citations.
Always check important claims against the source.

## Using the app

1. Create an account and check **Settings** for verification and usage.
2. Add PDF, DOCX, TXT or Markdown files under **Documents**, or import a public
   webpage or a YouTube URL. Captions must be available for video imports.
   Image-only PDFs need text extraction before upload. Organize files in folders.
3. Wait for indexing to finish. Retry a failed index after checking the file
   and storage. A summary samples excerpts and may omit details.
4. In **Chat**, select the full library, a folder or a single document. Ask about
   a specific page, read the streaming response and inspect its citations.
5. Use global search to find documents, conversations or individual messages.
   Resume, rename, regenerate, share or export a conversation from the interface.

## Local setup

Use the CI versions of Python 3.12, Node.js 24 and PostgreSQL 17. Start with an
empty database owned by your development role. Run from the repository root.

```sh
python -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

In PowerShell use `venv\Scripts\Activate.ps1` and `Copy-Item .env.example .env`.
Set the configuration below before starting the API. Keep real secrets out of Git.
The first embedding request may download model weights.

```sh
python -m uvicorn app.main:app --reload --port 8000
```

In a second terminal run the frontend.

```sh
cd frontend
npm ci
npm run dev
```

Open [the UI](http://localhost:5173). The browser defaults to
`http://localhost:8000` for the API. Change `VITE_API_BASE_URL` in
`frontend/.env` before starting Vite or building for deployment.

## Configuration

| Setting | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection URL. SQLite is supported for isolated development. |
| `ENVIRONMENT`, `SECRET_KEY` | Set production explicitly on deployed servers. Use a strong random signing secret of at least 32 bytes. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Session lifetime, default 1440 minutes |
| `GROQ_API_KEY`, `GROQ_MODEL` | AI credentials and model, default model `openai/gpt-oss-20b` |
| `ALLOWED_ORIGINS`, `FRONTEND_URL` | Comma-separated trusted frontend origins and the public base URL for email links |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Configure reset and verification delivery. Port 465 uses implicit TLS, other ports require STARTTLS. |
| `SHOW_DEV_EMAIL_LINKS` | Default 0. Enable only on an isolated local machine without SMTP. |
| `REQUIRE_VERIFIED_EMAIL` | Optional verification policy from PR #55. Enable with 1 only after testing delivery. |
| `UPLOAD_DIR`, `CHROMA_PERSIST_DIR` | Separate persistent file and vector directories |
| `MAX_UPLOAD_SIZE_MB` | Per-file limit, default 50 MiB. Word body XML has a separate 16 MiB limit. |
| `USER_DOCUMENT_LIMIT`, `USER_STORAGE_LIMIT_MB` | Defaults of 100 documents and 250 MiB per account |
| `USER_DAILY_QUERY_LIMIT` | Default 200 AI attempts per account, resets at UTC midnight |

A chat attempt counts before query planning and includes regenerations and
interrupted streams. Deleting history does not restore credits. With the shared
budget in PR #53, each summary counts once, including an automatic fallback.
If retrieval finds no usable passages, chat returns HTTP 422 before generating
an answer or changing history. The attempt still counts because query planning
may already have used the model. An empty library is rejected before planning.
A 429 can indicate this daily cap or a temporary provider rate limit.

## Architecture

React, TypeScript and Zustand manage the browser UI. FastAPI handles authentication,
uploads, background indexing, retrieval and chat. PostgreSQL stores ownership,
metadata, quotas and conversation history. Chroma stores local embeddings
generated with all-MiniLM-L6-v2. Retrieval combines semantic matches, keyword
search, reciprocal rank fusion and page filters.

| Path | Contents |
|---|---|
| `app/api`, `app/schemas` | HTTP routes, validation and pagination |
| `app/services`, `app/rag`, `app/prompts` | Generation, retrieval, ingestion and usage accounting |
| `app/core`, `app/models`, `app/repositories` | Configuration, database, sessions and diagnostics |
| `migrations/versions` | Alembic revisions |
| `frontend/src` | Pages, stores, services and UI components |
| `tests`, `frontend/tests`, `scripts` | Automated tests, synthetic checks and operational tools |

## Checks

Run the backend suite from the repository root with the virtual environment
active. Use a disposable database for the PostgreSQL test. Run the two suites
in separate processes.

```sh
HF_HUB_OFFLINE=1 python -m unittest discover -s tests -v
DATABASE_URL="$TEST_DATABASE_URL" python -m unittest discover -s tests -p postgres_smoke.py -v
python -m scripts.check_concurrency
```

Run the frontend checks after installing dependencies. The browser tests start
local servers on ports 5198 and 8198 and expect the backend environment in `venv`.
Set `BROWSER_PATH` to an existing Chrome executable or install Chromium as below.

```sh
cd frontend
npm run lint
npm test
npm run build
npx playwright install chromium
npm run test:browser
```

Focused retrieval keeps passages with matching topic terms, an exact identifier
or cosine similarity of at least 0.35. Page-only requests and broad overviews
can sample without a topic match. The threshold is a starting point for MiniLM.
Evaluate it against representative questions before tuning it for your library.

Run `python -m scripts.check_rag` for the optional live synthetic evaluation.
The answer check accepts bare codes or simple statements such as “The orchard project code is LIME-734 [Page 1].” It rejects additional prose, including valid paraphrases outside the fixture grammar. This is a conservative regression check for the seeded facts.
It consumes Groq quota. The expanded evaluator in PR #56 reports separate
scores for expected codes, supporting evidence and inline page references.
These synthetic regression checks cover only the supplied examples.

For the mixed workload in PR #57, set `LOAD_TEST_DATABASE_URL` to a disposable
PostgreSQL database and run `python -m scripts.check_load --users 4 --rounds 3`.
This uses synthetic model responses and real database and indexing operations.

## Database upgrades

See [schema releases](docs/schema.md) and the [restore drill](docs/recovery.md).
The backend runs Alembic at startup against the configured `DATABASE_URL`.
Use a separate development database and back up production before upgrading.
Revision `0001` adopts existing tables and adds missing legacy columns. Revision
`0002` adds query indexes and requires owners for conversations and documents,
plus a conversation, role and content for each message. If a required field
contains NULL, startup stops and identifies the column. Review those records
and restore the correct values before retrying. Never guess ownership.

From the repository root with the virtual environment activated, run
`python -m alembic current` to inspect the version and
`python -m app.core.migrations` to migrate explicitly. Restore a matching backup for rollback. The baseline cannot be dropped through Alembic.

## Deployment Guide

New accounts and password changes use Argon2id. Existing bcrypt hashes remain
valid until users change their passwords. Encourage existing users with passwords
longer than 72 UTF-8 bytes to change them. Allow about 64 MiB per concurrent
Argon2 operation and deploy compatible readers before accepting new hashes
during a rolling upgrade.

1. **Database**: Create a PostgreSQL instance on [Neon](https://neon.tech/) or [Supabase](https://supabase.com/) and copy the connection URL.
2. **Backend (Render / Railway)**:
   - Build command: `pip install -r requirements.txt`
   - Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - Set `ENVIRONMENT=production`, `DATABASE_URL`, `SECRET_KEY`, `GROQ_API_KEY`, `GROQ_MODEL`, and `ALLOWED_ORIGINS` (your deployed frontend URL).
   - Mount a persistent disk and point `UPLOAD_DIR` and `CHROMA_PERSIST_DIR` to the mounted path so uploads and vectors persist across restarts.
3. **Frontend (Vercel / Netlify)**:
   - Root directory: `frontend`
   - Build command: `npm run build` (`dist` output)
   - Set `VITE_API_BASE_URL` to your deployed backend URL.

---

### Updating an existing Railway deployment

Before pushing to a branch that automatically deploys, inspect the backend service's
[Railway volume](https://docs.railway.com/volumes) and both storage paths. Back up
the uploads, Chroma directory and database before changing the mount or redeploying.
For a volume mounted at `/data`, use separate directories such as
`UPLOAD_DIR=/data/documents` and `CHROMA_PERSIST_DIR=/data/chroma_db`.
Changing those settings does not copy existing data. Preserve the paths stored in
`documents.filepath` or migrate them together with the files.

Startup adds the nullable `documents.index_key` column and resumes interrupted
uploads. Existing numeric vector IDs remain searchable. New uploads and reindexes
use versioned indexes, so an older backend cannot reliably search them after rollback.
Use one backend instance with local Chroma storage.

### On-demand AI diagnostics

Leave `AI_DIAGNOSTIC_USER_IDS` empty to disable access. To enable it, set a
comma-separated list of trusted existing account IDs and restart the API.
Send `POST /diagnostics/ai` with a bearer token and no body. The normal email
verification policy applies. A configured Groq call uses one daily attempt,
even on failure. It sends only a fixed prompt, with no retries and a 10-second
provider timeout. The first local embedding can take longer to load.

HTTP 200 means a nonempty completion, a finite nonzero embedding and a
successful search in the existing nonempty collection. No matching document
is required. This does not measure answer quality. HTTP 503 reports degraded
components. An empty collection needs indexed data, and `readable` means
the count succeeded but the embedding was unavailable to test search.
Missing credentials, restricted access and exhausted quota return 401, 403
and 429 respectively. Use the passive routes for automatic monitoring.

After deployment, check `GET /health`. The `railway_storage` field reports
`configured` when both paths are writable under the detected volume during the check.
Investigate any other value on Railway. Confirm persistence by querying a test
PDF and generating its summary again after a subsequent restart. A failed DELETE
leaves the document excluded from search. Retry deletion from Documents to finish cleanup.

Run `python -m scripts.probe "$API_URL"` from an external monitor.
Alert on nonzero exits. With PR #51, storage is rechecked on each readiness
request and an unavailable Railway mount causes HTTP 503. A healthy response
does not verify live inference, mail delivery or vector search quality.

## API reference

The running API publishes [Swagger UI](http://localhost:8000/docs) and
`/openapi.json`. Send `Authorization: Bearer <access_token>` on authenticated
requests. Registration and login accept JSON and return a user and access token.
To test in Swagger UI, expand `POST /auth/login`, select **Try it out**, enter
your test email and password as JSON, then select **Execute**. Copy the
`access_token` value without quotes. Click **Authorize**, paste the token alone
in **Value**, then select **Authorize** and **Close**. Run `GET /auth/me` to
check your profile. Swagger adds the Bearer prefix automatically.

The web app sends `X-Session-ID: new` on login and registration. It receives
an HttpOnly session cookie and a separate `session_id` for the request header.
Both are required for browser authentication. Password changes replace both.
The first visit after upgrading removes the old localStorage token and requires
a fresh login. Logout clears the browser cookie and local identifier. If offline,
only the identifier is cleared. Logout does not revoke other devices.

Use the same hostname for both local servers. In production, serve the UI and
API over HTTPS on the same site (for example `app.example.com` and
`api.example.com`) to avoid third-party cookie blocking. Set
`ENVIRONMENT=production` and include the exact UI origin in `ALLOWED_ORIGINS`.
Wildcard origins cannot be used with credentialed browser requests.

Only the routes in the first table are public.

| Public route | Purpose |
|---|---|
| `GET /` | Service version |
| `GET /live` | Process liveness |
| `GET /health` | Readiness and passive AI diagnostics |
| `POST /auth/register` | Create an account with name, email and password |
| `POST /auth/login` | Exchange email and password for a session |
| `POST /auth/forgot-password` | Request a reset email with a generic response |
| `POST /auth/reset-password` | Submit token and new_password to reset credentials |
| `POST /auth/verify-email` | Verify the email token |
| `GET /shared/{share_token}` | Read a shared conversation |

| Authenticated route | Purpose |
|---|---|
| `POST /diagnostics/ai` | Run active AI checks for designated operators |
| `GET /auth/me` | Read the signed-in profile |
| `POST /auth/logout` | Clear the browser session cookie using the matching X-Session-ID |
| `GET /auth/usage` | Check document, storage and daily AI usage |
| `PUT /auth/profile` | Update the display name |
| `PUT /auth/change-password` | Change password and replace the current token |
| `POST /auth/resend-verification` | Send a new verification link |
| `GET /documents` | List documents with optional search and folder filters |
| `GET /documents/stats` | Read storage, document, page and indexing counts |
| `GET /documents/folders` | List stored folder names |
| `POST /documents/upload` | Submit multipart file and optional folder |
| `POST /documents/from-url` | Submit JSON with url and optional folder |
| `PATCH /documents/{document_id}/folder` | Move a document or clear its folder |
| `POST /documents/{document_id}/summary` | Request a summary from sampled excerpts |
| `POST /documents/{document_id}/reindex` | Rebuild the index from stored content |
| `DELETE /documents/{document_id}` | Remove the document and its vectors |
| `POST /chat` | Ask a question and receive an answer with citations |
| `POST /chat/stream` | Receive incremental chat events |
| `GET /conversations` | List conversations with optional title search |
| `DELETE /conversations` | Delete all owned conversations |
| `GET /conversations/{conversation_id}` | Load a page of messages |
| `PATCH /conversations/{conversation_id}` | Rename a conversation |
| `DELETE /conversations/{conversation_id}` | Delete one conversation |
| `POST /conversations/{conversation_id}/regenerate` | Replace the last answer |
| `POST /conversations/{conversation_id}/regenerate/stream` | Stream a replacement answer |
| `POST /conversations/{conversation_id}/share` | Get or create a read-only link |
| `DELETE /conversations/{conversation_id}/share` | Revoke the link |
| `GET /search` | Search documents, folders, conversations and messages with q |

Document, conversation and message lists support `limit` (1–100, default 50)
and `offset` (default 0). Read `X-Total-Count` after filtering. Message offsets
start from the newest message. Each page is displayed oldest first.

### Asking a question

Wait until the document status is `indexed`. Use the returned document ID
or a folder name to narrow retrieval. Omit both to search the full library.
For a follow-up, include the conversation ID returned by the previous turn.

```bash
curl -N "$API_URL/chat/stream" \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  --data '{"message":"Which dates appear on page 2?","document_id":1}'
```

Parse the JSON in each server-sent `data:` event. Append `token.content` as it
arrives. A `done` event includes the saved conversation ID and sources. An
`error` event or disconnection before `done` means the client should reload
history before retrying. Check the HTTP status before reading the stream.

### Sharing and data handling

Migration 0009 saves the document or folder used for the last successful chat turn, including regeneration. Reopening a conversation restores that selection. Earlier conversations have no saved filter until their next successful turn.
Follow-ups to `/chat` and `/chat/stream` inherit the saved filter when both `document_id` and `folder` are omitted. Providing either field replaces the selection, including an explicit null to clear it.
Both regeneration endpoints reuse that filter when the body is omitted or empty. Send `{"document_id": null, "folder": null}` to explicitly search all documents.

On versions before migration 0008, shared links show future messages too.
After deploying PR #52, older links expire. New links freeze the public title
and messages at creation. Revoke and share again to publish an update. Upgrade
all backend instances together to avoid serving the previous live behavior.

Anyone with a public link can read the shared messages, title, source filenames
and page numbers. Keep the URL private. Source snippets stay in the owner view,
but generated message text can quote the original files. Revocation stops future
access through the link. It cannot recall copies. Use the conversation menu to
export Markdown or open the print view for PDF. Retry exports if history changes.

Document excerpts, user prompts and recent conversation context may be sent to
Groq. Embeddings run locally. Allow the first model download from Hugging Face.
Web imports contact remote sites and require accessible HTML or YouTube captions.
