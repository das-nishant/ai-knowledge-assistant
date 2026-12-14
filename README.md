# AI Knowledge Assistant — Full-Stack RAG SaaS Application

[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?style=flat-square&logo=fastapi)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/Frontend-React%2019-61DAFB?style=flat-square&logo=react)](https://react.dev/)
[![Vite](https://img.shields.io/badge/Bundler-Vite%208-646CFF?style=flat-square&logo=vite)](https://vitejs.dev/)
[![PostgreSQL](https://img.shields.io/badge/Database-PostgreSQL-4169E1?style=flat-square&logo=postgresql)](https://www.postgresql.org/)
[![ChromaDB](https://img.shields.io/badge/VectorDB-ChromaDB-FF6F61?style=flat-square)](https://www.trychroma.com/)
[![Groq](https://img.shields.io/badge/LLM-Groq%20AI-F05032?style=flat-square)](https://groq.com/)
[![TailwindCSS](https://img.shields.io/badge/Styling-TailwindCSS%20v4-38BDF8?style=flat-square&logo=tailwindcss)](https://tailwindcss.com/)

A full-stack **Retrieval-Augmented Generation (RAG)** SaaS application built with **FastAPI**, **React + TypeScript + Vite**, **PostgreSQL**, **ChromaDB**, and **Groq LLM** (`openai/gpt-oss-20b` by default via `GROQ_MODEL`).

Users can upload private PDF documents, generate instant AI executive summaries, ask natural follow-up questions, and receive grounded answers with inline `[Page X]` citations and interactive source snippet previews.

---

## Key Features

- **Non-Blocking PDF Upload & Background Indexing**: Streams uploads with configurable size limits (default `50 MB`), UUID-prefixed collision-safe filenames, and FastAPI `BackgroundTasks` for PDF parsing and ChromaDB embedding. Tracks live `processing`, `indexed`, and `failed` status.
- **Upgraded RAG Retrieval Pipeline**:
  - **MMR (Maximal Marginal Relevance) Search** (`k=6`, `lambda_mult=0.7`) with automatic runtime fallback to similarity search.
  - **Conversational Query Reformulation**: Rewrites follow-up questions (e.g., *"How many layers does it have?"*) into standalone search queries using recent chat turns.
  - **Smart Page Filtering**: Detects page references (`"page 5"`, `"p. 12"`, `"page number 50"`) and merges targeted 1-indexed ChromaDB page results.
  - **PDF Text Cleaning**: Fixes broken hyphenations across line breaks and normalizes whitespace before chunking (`chunk_size=1000`, `chunk_overlap=200`).
- **Grounded Answers, Citations & Regenerate**: System prompt enforces document-grounded answers with inline `[Page X]` citations, clickable source snippet modals, and clean response regeneration (`POST /conversations/{id}/regenerate`) without duplicating user messages.
- **Token Budget & Rate-Limit Protection**: `8,000`-character context budget with automatic `413` / TPM fallback retry.
- **AI Executive Summaries**: One-click **AI Summary** modal generating an executive overview, key takeaways, and suggested questions per PDF.
- **Account & History Controls**: JWT authentication, password visibility toggles, Edit Profile, Change Password, conversation search/rename/bulk-clear, and one-click Markdown (`.md`) chat export.
- **Multi-Tenant Isolation**: Documents, conversations, and ChromaDB metadata (`user_id`, `document_id`) are strictly isolated per user.

---

## System Architecture

```mermaid
flowchart TD
    User([User Browser]) -->|React 19 + Vite + TypeScript| FE[Frontend SPA]
    FE -->|REST API + JWT Bearer| API[FastAPI Backend]

    subgraph Backend Services
        API --> Auth[Auth & Profile - JWT / Argon2id]
        API --> DocService[Document Service]
        API --> ChatService[RAG Chat Engine]
    end

    subgraph Data & Storage Layers
        Auth --> DB[(PostgreSQL)]
        DocService --> DB
        DocService --> Disk[UUID-Scoped PDF Storage]
        DocService --> BG[Background Indexer]

        BG --> Loader[pypdf + Text Cleaner]
        Loader --> Splitter[Recursive Text Splitter]
        Splitter --> Embeddings[HuggingFace all-MiniLM-L6-v2]
        Embeddings --> Chroma[(ChromaDB Vector Store)]

        ChatService --> Chroma
        ChatService --> LLM[Groq LLM via GROQ_MODEL]
    end
```

---

## Project Directory Structure

```text
ai-knowledge-assistant/
├── app/
│   ├── main.py                         # FastAPI app, lifespan DB init, CORS, /health
│   ├── api/
│   │   ├── auth.py                     # Register, login, profile update, password change
│   │   ├── chat.py                     # Chat Q&A, regenerate, conversation CRUD & bulk clear
│   │   ├── document.py                 # PDF upload, stats, AI summary, delete, reindex
│   │   └── deps.py                     # JWT auth & DB session dependencies
│   ├── core/
│   │   ├── config.py                   # Env config (DB, Groq, JWT, CORS, storage paths)
│   │   ├── database.py                 # SQLAlchemy engine & SessionLocal
│   │   └── security.py                 # Argon2id password hashing & JWT helpers
│   ├── models/                         # SQLAlchemy ORM models (User, Document, Conversation, Message)
│   ├── prompts/
│   │   ├── rag_prompt.py               # Grounded RAG prompt with history & citation rules
│   │   └── chat_prompt.py              # General conversational prompt template
│   ├── rag/
│   │   ├── loader.py                   # pypdf PDF text extractor
│   │   ├── splitter.py                 # Hyphen/whitespace cleaner & chunk splitter
│   │   ├── embeddings.py               # Cached HuggingFace sentence-transformer model
│   │   ├── vectorstore.py              # ChromaDB indexing (1-indexed pages) & vector deletion
│   │   ├── retriever.py                # MMR / similarity retrieval with runtime fallback
│   │   └── rag_chain.py                # Standalone RAG helper chain
│   ├── repositories/                   # PostgreSQL CRUD & batched conversation stats queries
│   ├── schemas/                        # Pydantic v2 request/response schemas & validators
│   └── services/
│       └── chat_service.py             # Query reformulation, RAG pipeline & regenerate logic
├── frontend/
│   ├── index.html                      # App entry HTML
│   ├── package.json                    # Frontend dependencies & scripts
│   ├── vite.config.ts                  # Vite config & /api dev proxy
│   └── src/
│       ├── components/                 # Layout, Navbar, Sidebar, ProtectedRoute
│       ├── pages/                      # Login, Register, Dashboard, Chat, Documents, History, Settings
│       ├── services/                   # Axios client (VITE_API_BASE_URL) & API wrappers
│       ├── store/                      # Zustand state stores (auth, chat, document polling)
│       └── types/                      # TypeScript interfaces
├── tests/
│   └── test_api.py                     # FastAPI integration & RAG helper unit tests
├── .env.example                        # Environment variable template
├── .gitignore
├── requirements.txt
└── README.md
```

---

## Prerequisites & Local Setup

### Prerequisites
- **Python** 3.10+
- **Node.js** 18+
- **PostgreSQL** (local service or cloud instance such as Neon / Supabase)
- **Groq API Key** ([console.groq.com](https://console.groq.com/))

### 1. Backend Setup (FastAPI)

1. **Clone the repository**:
   ```powershell
   git clone https://github.com/das-nishant/ai-knowledge-assistant.git
   cd ai-knowledge-assistant
   ```

2. **Create and activate a virtual environment**:
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate
   ```

3. **Install Python dependencies**:
   ```powershell
   pip install -r requirements.txt
   ```

4. **Configure environment variables**:
   Copy `.env.example` to `.env` in the project root and fill in your values:
   ```env
   DATABASE_URL=postgresql://postgres:your_postgres_password@localhost:5432/ai_knowledge_assistant
   ENVIRONMENT=development
   SECRET_KEY=replace_with_a_strong_random_secret_key
   GROQ_API_KEY=gsk_your_groq_api_key_here
   GROQ_MODEL=openai/gpt-oss-20b
   ALLOWED_ORIGINS=http://localhost:5173,http://localhost:5174
   UPLOAD_DIR=app/data/documents
   CHROMA_PERSIST_DIR=app/data/chroma_db
   MAX_UPLOAD_SIZE_MB=50
   ```

5. **Start the FastAPI backend**:
   ```powershell
   .\venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
   ```
   API runs at `http://localhost:8000` (Swagger docs at `http://localhost:8000/docs`).

### 2. Frontend Setup (React + Vite)

1. **Navigate to `frontend` and install packages**:
   ```powershell
   cd frontend
   npm install
   ```

2. **Start the Vite dev server**:
   ```powershell
   npm run dev
   ```
   App runs at `http://localhost:5173`. Optionally set `VITE_API_BASE_URL` in `frontend/.env` to point at a remote backend URL.

---

## Running Tests & Quality Checks

**Backend unit & API integration tests** (uses isolated in-memory SQLite and mocked RAG/LLM calls):
```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```

**Frontend lint & production build**:
```powershell
cd frontend
node --test tests/chatStore.test.mjs
npm run lint
npm run build
```

---

## Database upgrades

The backend runs Alembic at startup against the configured `DATABASE_URL`.
Use a separate development database and back up production before upgrading.
Revision `0001` adopts existing tables and adds missing legacy columns. Revision
`0002` adds query indexes and requires owners for conversations and documents,
plus a conversation, role and content for each message. If a required field
contains NULL, startup stops and identifies the column. Review those records
and restore the correct values before retrying. Never guess ownership.

From the repository root with the virtual environment activated, run
`python -m alembic current` to inspect the version and
`python -m alembic upgrade head` to migrate explicitly. Restore a matching backup for rollback. The baseline cannot be dropped through Alembic.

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
   - Mount a persistent disk and point `UPLOAD_DIR` and `CHROMA_PERSIST_DIR` to the mounted path so PDFs and vectors persist across restarts.
3. **Frontend (Vercel / Netlify)**:
   - Root directory: `frontend`
   - Build command: `npm run build` (`dist` output)
   - Set `VITE_API_BASE_URL` to your deployed backend URL.

---

### Updating an existing Railway deployment

Before pushing to a branch that automatically deploys, inspect the backend service's
[Railway volume](https://docs.railway.com/volumes) and both storage paths. Back up
the PDFs, Chroma directory and database before changing the mount or redeploying.
For a volume mounted at `/data`, use separate directories such as
`UPLOAD_DIR=/data/documents` and `CHROMA_PERSIST_DIR=/data/chroma_db`.
Changing those settings does not copy existing data. Preserve the paths stored in
`documents.filepath` or migrate them together with the PDFs.

Startup adds the nullable `documents.index_key` column and resumes interrupted
uploads. Existing numeric vector IDs remain searchable. New uploads and reindexes
use versioned indexes, so an older backend cannot reliably search them after rollback.
Use one backend instance with local Chroma storage.

After deployment, check `GET /health`. The `railway_storage` field reports
`configured` when both paths are writable under the detected volume at startup.
Investigate any other value on Railway. Confirm persistence by querying a test
PDF and generating its summary again after a subsequent restart. A failed DELETE
leaves the document excluded from search. Retry deletion from Documents to finish cleanup.

## API Reference

List documents, conversations and conversation messages with `limit` (1 to 100,
default 50) and `offset` (default 0). Responses keep their existing JSON shapes
and include `X-Total-Count` after ownership and search filters. For chat detail,
offset counts from the newest message. Each page displays oldest first.
Both list routes support `search` by filename or conversation title.

The health endpoint checks database readiness without contacting AI providers. Storage status reflects the startup probe.

| Endpoint | Method | Description |
| :--- | :---: | :--- |
| `/` | `GET` | Service status banner |
| `/live` | `GET` | Process liveness |
| `/health` | `GET` | Database readiness (503 on failure) and passive AI configuration. This does not contact Groq or load embeddings. |
| `/auth/register` | `POST` | Register a new user account |
| `/auth/login` | `POST` | Authenticate user and issue JWT token |
| `/auth/me` | `GET` | Fetch current authenticated user profile |
| `/auth/profile` | `PUT` | Update current user display name |
| `/auth/change-password` | `PUT` | Change current user password |
| `/documents` | `GET` | List user documents (supports `?search=`) |
| `/documents/stats` | `GET` | Get document count, page count, and storage size |
| `/documents/upload` | `POST` | Upload PDF and queue background vector indexing |
| `/documents/{id}/summary` | `POST` | Generate AI executive summary & key takeaways |
| `/documents/{id}/reindex` | `POST` | Re-index PDF chunks into ChromaDB |
| `/documents/{id}` | `DELETE` | Delete PDF file, DB record, and Chroma vectors |
| `/chat` | `POST` | Ask a RAG question and receive a cited answer |
| `/conversations` | `GET` | List user conversations with counts and previews |
| `/conversations` | `DELETE` | Delete all conversations for the current user |
| `/conversations/{id}` | `GET` | Get conversation details and message history |
| `/conversations/{id}` | `PATCH` | Rename a conversation title |
| `/conversations/{id}/regenerate` | `POST` | Regenerate the last assistant reply without duplicating the prompt |
| `/conversations/{id}` | `DELETE` | Delete a single conversation |

### Verifying document retrieval

Run `python -m unittest discover -s tests -v` from the repository root.
The Chroma integration test uses deterministic embeddings and a temporary database.

For an optional live check, configure `GROQ_API_KEY` securely and run
`python -m scripts.check_rag`. This may download all-MiniLM-L6-v2 from
Hugging Face and consume Groq quota. It indexes two synthetic pages with identical filenames in a temporary
database. It checks both answers, source IDs and the exact unrelated-question response. CI runs offline.
