# arjiRAG

arjiRAG is a local-first, multi-tenant knowledge assistant MVP. The React app talks to FastAPI; FastAPI verifies Supabase access tokens, stores app metadata in Supabase Postgres, indexes text in Qdrant, embeds with a local Sentence Transformers model, and calls Groq for grounded chat answers.

## What is included

- Responsive landing, sign-in/sign-up, creator workspace, knowledge base, assistant settings, chat, and public share pages.
- Sign-up creates an immediately usable Supabase Auth account; the backend confirms it so no verification email is required. Signup is limited to five attempts per IP per hour.
- PDF, DOCX, TXT, and manual text ingestion with size/type checks, text extraction, chunking, local embeddings, and Qdrant indexing.
- Ownership checks in the API, scoped vector searches, RLS SQL, opaque share tokens, public read-only chat, and citation validation.
- Embedded local Qdrant with persistent storage. No Docker, hosted vector database, or paid service is required for local development.

This is a production-minded MVP, not a security audit or a guarantee against hallucinations. Signup and public chat have lightweight in-process rate limits; use a shared limiter for multi-worker deployments. Because signup skips inbox verification, Supabase marks the supplied email as confirmed without proving ownership; users should enter an email they control so password recovery can work. Supabase secret and Groq keys belong only in the backend environment.

## Prerequisites

- Python 3.11+ (3.12 is supported)
- Node.js 20+ and npm
- A Supabase project (Free plan is sufficient for development) and Groq API key for generated answers

## Quick start

1. Create a Supabase project. In **Project Settings → API**, copy the Project URL, anon/publishable key, and service-role/secret key. Keep the service role key private.
2. In Supabase SQL Editor, run [`supabase/schema.sql`](supabase/schema.sql).
3. Copy `backend/.env.example` to `backend/.env` and fill in Supabase values and `GROQ_API_KEY`. Copy `frontend/.env.example` to `frontend/.env.local` and fill in the Supabase URL and anon key. In PowerShell, from the project root: `Copy-Item backend/.env.example backend/.env` and `Copy-Item frontend/.env.example frontend/.env.local`.
4. Qdrant runs embedded in the backend by default and persists data under `backend/data/qdrant`; no separate database server is needed.
5. In a terminal: `cd backend`, create/activate a virtual environment, then `pip install -r requirements.txt` and `uvicorn app.main:app --reload`.
6. In another terminal: `cd frontend`, run `npm install` then `npm run dev`.
7. Open `http://localhost:5173`, sign up, create your knowledge base, add documents, then configure/share your assistant.

The first local embedding run downloads the selected model and needs internet access. If Groq is unset, ingestion still works; chat responds with a clear configuration error. The app never silently substitutes a paid model.

## Environment variables

See [`backend/.env.example`](backend/.env.example). **Paste your Groq API key into `GROQ_API_KEY` in `backend/.env`** (the file under `backend`, not the frontend). This is Groq (the API provider in the brief), not xAI's Grok. The default model is `openai/gpt-oss-20b`; change `GROQ_MODEL` only to a model shown as available in your Groq account. Never use a `VITE_` prefix for secrets. Restart FastAPI after changing it. Do not commit `.env` files.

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

For a no-recurring-cost starter deployment, put the static frontend on Cloudflare Pages and run FastAPI plus embedded local Qdrant on a computer you control that stays online. Qdrant data needs persistent disk. Supabase Free can pause an inactive project, while Qdrant Cloud currently asks for a credit card even for its free cluster, so this app does not depend on it.

To publish the frontend without a Git repository, set production values in `frontend/.env.local`, run `npm run build` from `frontend`, then use Cloudflare Pages **Direct Upload** to upload `frontend/dist`. Cloudflare assigns a `*.pages.dev` address, so you do not need to buy a domain for the frontend. The backend still needs a public HTTPS URL. A Cloudflare Quick Tunnel can provide a temporary `trycloudflare.com` URL for demos, but it changes/stops with the tunnel and is not production hosting. A stable named Cloudflare Tunnel requires a domain; without buying a domain or finding a genuinely free stable backend host, public sharing will not have a permanent endpoint. Your computer must stay online while serving FastAPI and Qdrant. Cloudflare Pages has free-plan limits; confirm current terms before launch.

Run the API on your own computer or a VM where you have persistent disk and enough memory for the local embedding model; do not assume a hosted free VM will stay awake or preserve Qdrant data. This embedded setup is intended for one API worker. Cloudflare Tunnel is available on all plans, but Quick Tunnels are temporary testing links, not production endpoints.

Set `VITE_API_URL` to the HTTPS URL of your API at frontend build time. On the API host, set all backend variables from `.env.example`, especially `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `GROQ_API_KEY`, `GROQ_MODEL`, and exact frontend origin(s) in `CORS_ORIGINS`. Legacy Supabase key variable names remain accepted. Keep `QDRANT_URL=local` and set a persistent `QDRANT_LOCAL_PATH` for the no-Docker embedded database. For Qdrant Cloud, set `QDRANT_URL` to the cluster HTTPS endpoint and `QDRANT_API_KEY` to its database API key. Configure Supabase Auth **Site URL** and redirect URLs for your deployed frontend. Use HTTPS and persistent storage for Qdrant and uploads.

## Run and inspect

- API health: `GET /health`
- Interactive API docs in development: `http://localhost:8000/docs`
- Frontend dev server: `http://localhost:5173`
- Embedded Qdrant data: `backend/data/qdrant` (when running the API from the `backend` directory)

## Verify Supabase and Qdrant connections

After setting `backend/.env` and running `supabase/schema.sql`, run `cd backend` then `python -m app.verify_connections`. The command checks the Supabase metadata table, creates or verifies the configured Qdrant collection using the embedding model's actual dimension, ensures tenant/document filter indexes exist, extracts and chunks the sample TXT file, embeds and inserts its chunks, retrieves the known return-period fact with tenant filters, and deletes the test points. It reports status and redacted error details only; it never prints key values. Use a Qdrant Cloud database key with collection write/manage access for this check.

If the schema was installed before backend service-role grants were added, run [`supabase/service_role_grants.sql`](supabase/service_role_grants.sql) once in Supabase SQL Editor. This grants the backend's secret-key role access to the metadata tables; browser access remains protected by RLS.

## Known limits

- One knowledge base per account in the UI; schema supports multiple.
- Uploads and conversations are local metadata/files plus Supabase records; the MVP does not include background workers, virus scanning, or production-grade distributed rate limiting.
- Groq free quotas and model availability vary by account and can change. The selected model is configurable via `GROQ_MODEL`.
- Embedded local Qdrant and uploaded files require persistent disk. A sleeping or deleted free service can make the app unavailable.
- Retrieved evidence, thresholds, abstention, and citation validation reduce risk but cannot guarantee factual answers.

## Tests

Run backend unit tests with `cd backend && pytest`. Several tests use temporary files and in-memory fake adapters, so they do not require Supabase, Qdrant, or a Groq key.
