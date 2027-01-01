# arjiRAG

arjiRAG is a multi-tenant knowledge assistant MVP. The React app talks to FastAPI; FastAPI verifies Supabase access tokens, stores app metadata and private originals in Supabase, indexes text in Qdrant Cloud using Cloud Inference, and calls Groq for grounded chat answers.

## What is included

- Responsive landing, sign-in/sign-up, creator workspace, knowledge base, assistant settings, chat, and public share pages.
- Sign-up creates an immediately usable Supabase Auth account; the backend confirms it so no verification email is required. Signup is limited to five attempts per IP per hour.
- PDF, DOCX, TXT, and manual text ingestion with size/type checks, text extraction, chunking, Qdrant Cloud Inference, and Qdrant indexing.
- Ownership checks in the API, scoped vector searches, RLS SQL, opaque share tokens, public read-only chat, and citation validation.
- Qdrant Cloud vector storage and private Supabase Storage originals. The backend does not load a local embedding model or require Docker.

This is a production-minded MVP, not a security audit or a guarantee against hallucinations. Signup and public chat have lightweight in-process rate limits; use a shared limiter for multi-worker deployments. Because signup skips inbox verification, Supabase marks the supplied email as confirmed without proving ownership; users should enter an email they control so password recovery can work. Supabase secret and Groq keys belong only in the backend environment.

## Prerequisites

- Python 3.11+ (3.12 is supported)
- Node.js 20+ and npm
- A Supabase project with Auth, Postgres, and Storage; a Qdrant Cloud cluster with Cloud Inference; and a Groq API key for generated answers

## Quick start

1. Create a Supabase project. In **Project Settings → API**, copy the Project URL, anon/publishable key, and service-role/secret key. Keep the service role key private.
2. In Supabase SQL Editor, run [`supabase/schema.sql`](supabase/schema.sql), then [`supabase/storage.sql`](supabase/storage.sql) to create the private originals bucket and add `documents.storage_path`.
3. Copy `backend/.env.example` to `backend/.env` and fill in Supabase values and `GROQ_API_KEY`. Copy `frontend/.env.example` to `frontend/.env.local` and fill in the Supabase URL and anon key. In PowerShell, from the project root: `Copy-Item backend/.env.example backend/.env` and `Copy-Item frontend/.env.example frontend/.env.local`.
4. Create a Qdrant Cloud cluster. Enable Cloud Inference and make `sentence-transformers/all-MiniLM-L6-v2` available. Set `QDRANT_URL` and `QDRANT_API_KEY` in `backend/.env`. Existing `arjirag_chunks` collections are checked for the required 384-dimensional cosine vector; incompatible collections are not recreated or migrated.
5. In a terminal: `cd backend`, create/activate a virtual environment, then `pip install -r requirements.txt` and `uvicorn app.main:app --reload`.
6. In another terminal: `cd frontend`, run `npm install` then `npm run dev`.
7. Open `http://localhost:5173`, sign up, create your knowledge base, add documents, then configure/share your assistant.

Embedding requests run through Qdrant Cloud Inference, so the backend does not download or load a local embedding model. If Groq is unset, chat responds with a clear configuration error.

## Environment variables

See [`backend/.env.example`](backend/.env.example). **Paste your Groq API key into `GROQ_API_KEY` in `backend/.env`** (the file under `backend`, not the frontend). This is Groq (the API provider in the brief), not xAI's Grok. The default model is `openai/gpt-oss-20b`; change `GROQ_MODEL` only to a model shown as available in your Groq account. `QDRANT_URL` and `QDRANT_API_KEY` point to Qdrant Cloud; Cloud Inference is required. `SUPABASE_STORAGE_BUCKET` defaults to the private `arjirag-documents` bucket. Never use a `VITE_` prefix for secrets. Restart FastAPI after changing it. Do not commit `.env` files.

Frontend uses `VITE_API_URL` (defaults to `http://localhost:8000`), `VITE_SUPABASE_URL`, and `VITE_SUPABASE_PUBLISHABLE_KEY` (legacy `VITE_SUPABASE_ANON_KEY` is accepted). These public browser credentials rely on RLS. The Supabase secret key and Groq key are backend-only.

## Deploying

### Deploy the frontend to Vercel

The Vite frontend is ready to deploy as a Vercel static site. From Vercel, import this GitHub repository and set **Root Directory** to `frontend`. Leave the framework preset as **Vite**; Vercel should use `npm run build` and `dist` as the output directory. The `frontend/vercel.json` rewrite lets client-side routes (including `/chat/...`) load when opened directly or refreshed.

In the Vercel project's **Settings → Environment Variables**, add these values for **Production** (and Preview too if you plan to test preview deployments):

| Name | Value |
| --- | --- |
| `VITE_API_URL` | The public HTTPS base URL of the FastAPI backend, with no trailing slash, for example `https://your-api.example.com` |
| `VITE_SUPABASE_URL` | Your Supabase project URL |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | Your Supabase `sb_publishable_...` key (the legacy anon key also works if named `VITE_SUPABASE_ANON_KEY`) |

Only the Supabase publishable/anon key belongs in the frontend. Never add the Supabase secret/service-role key, Groq key, or Qdrant API key to Vercel frontend variables. Vite embeds `VITE_` values into browser code, so they are visible to visitors. After adding or changing variables, redeploy so the frontend is rebuilt with the new values.

Vercel hosts only the frontend; it does not start the FastAPI backend. Deploy the backend separately, then set its `CORS_ORIGINS` to the exact Vercel site origin (for example `https://arjirag.vercel.app`, without a path or trailing slash). Also add the deployed frontend URL to Supabase Auth's Site URL and allowed redirect URLs. The frontend's API URL must point to the separately deployed backend over HTTPS.

### Deploy the backend to Render Free

The repository includes [`render.yaml`](render.yaml) for a native Python web service (no Docker). It uses `backend` as the service root, reads the Python version from `backend/.python-version`, installs `backend/requirements.txt`, runs Uvicorn on Render's `$PORT`, and uses `/health` for its health check. Create a **Blueprint** in Render from this GitHub repository, review the service settings, and enter these secrets when prompted:

- `CORS_ORIGINS`: the exact Vercel site origin, such as `https://arjirag.vercel.app`.
- `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, and `SUPABASE_SECRET_KEY`.
- `QDRANT_URL` and `QDRANT_API_KEY`.
- `GROQ_API_KEY`.

The Blueprint also sets `APP_ENV=production`, `QDRANT_COLLECTION=arjirag_chunks`, `SUPABASE_STORAGE_BUCKET=arjirag-documents`, and the default Groq model. Before deploying, run [`supabase/storage.sql`](supabase/storage.sql) in Supabase SQL Editor and enable Cloud Inference for the Qdrant cluster. Set Vercel's `VITE_API_URL` to the deployed Render HTTPS URL, then redeploy the frontend. Add the Vercel URL to Supabase Auth's Site URL and allowed redirect URLs.

Render Free has an ephemeral filesystem, so this backend stores originals in Supabase Storage and vectors in Qdrant Cloud. Free services can spin down when idle and have limited memory/CPU; Cloud Inference removes the local embedding model, but upload processing and external service availability still affect latency.

For local development, run the API from `backend` and the frontend from `frontend` as described above. The backend requires Qdrant Cloud with Cloud Inference and the configured private Supabase Storage bucket; it does not fall back to local Qdrant or local embeddings.

## Run and inspect

- API health: `GET /health`
- Interactive API docs in development: `http://localhost:8000/docs`
- Frontend dev server: `http://localhost:5173`
- Private Supabase Storage originals: bucket `arjirag-documents` (configurable through `SUPABASE_STORAGE_BUCKET`)

## Verify Supabase and Qdrant connections

After setting `backend/.env` and running `supabase/schema.sql` plus `supabase/storage.sql`, run `cd backend` then `python -m app.verify_connections`. The command checks the Supabase metadata table and that the configured Storage bucket exists and is private; it checks Qdrant Cloud connectivity, collection size/distance and tenant indexes, then probes Cloud Inference with a temporary document upsert, filtered query, foreign-tenant query, and point deletion. It reports safe error details only; it never prints key values. Use a Qdrant Cloud database key with collection write/manage access for this check.

If the schema was installed before backend service-role grants were added, run [`supabase/service_role_grants.sql`](supabase/service_role_grants.sql) once in Supabase SQL Editor. This grants the backend's secret-key role access to the metadata tables; browser access remains protected by RLS.

## Known limits

- One knowledge base per account in the UI; schema supports multiple.
- Conversations and application metadata use Supabase; uploaded originals use the private Supabase Storage bucket. The MVP does not include background workers, virus scanning, or production-grade distributed rate limiting.
- Groq free quotas and model availability vary by account and can change. The selected model is configurable via `GROQ_MODEL`.
- A sleeping free service or unavailable Supabase, Qdrant Cloud, or Groq service can make the app unavailable or slow to respond.
- Retrieved evidence, thresholds, abstention, and citation validation reduce risk but cannot guarantee factual answers.

## Tests

Run backend unit tests with `cd backend && pytest`. Several tests use temporary files and in-memory fake adapters, so they do not require Supabase, Qdrant, or a Groq key.
