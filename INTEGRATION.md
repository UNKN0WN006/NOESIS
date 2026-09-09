# NOESIS integration notes

## Runtime path

NOESIS uses a three-step request flow:

1. `POST /api/analyze` creates a session.
2. `GET /api/analyze/{session_id}/progress` returns progress, logs, status and any failure message.
3. `GET /api/analyze/{session_id}/result` returns the completed report.

The Next.js route `frontend/pages/api/analysis.ts` proxies these calls to FastAPI. This keeps the browser on the same origin as the frontend and avoids exposing the backend address in UI code.

## Start locally

Backend, from the repository root:

```bash
python -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
python -m backend.main
```

Frontend:

```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev
```

Open `http://localhost:3000`.

## Analysis source

`BOB_MODE=local` runs the deterministic source-assisted engine.

`BOB_MODE=cli` sends the repository snapshot prompt to `BOB_CLI_COMMAND` through stdin and expects JSON on stdout.

`BOB_MODE=http` POSTs the prompt to `BOB_API_ENDPOINT` and normalizes a JSON/text response.

The local engine is deliberately conservative. Selected source is inspected directly, but unknown authentication or validation is still recorded as **not observed**, not as a confirmed missing control. Local Python and JS/TS imports are resolved where they map to real repository files.

## Session behavior

Sessions are stored in memory. They are suitable for a single-process prototype, but they do not survive a restart and are not shared between multiple backend workers. A persistent store would be required before multi-instance deployment.

FastAPI executes the synchronous analysis worker through its background-task thread pool. This keeps the event loop available for progress requests while GitHub/network operations are running.

## GitHub behavior

The ingestion layer accepts direct HTTPS GitHub repository URLs. `GITHUB_TOKEN` is strongly recommended because v0.3.0 makes additional bounded blob requests for selected source files. Without a token, NOESIS automatically uses a smaller default source set. If GitHub cannot return the repository tree, the analysis fails rather than returning an empty low-risk report. If GitHub returns a truncated tree, the execution log marks report coverage as partial.

## Demo mode

Set this only in `frontend/.env.local` when intentionally testing the UI:

```env
NOESIS_DEMO_MODE=true
```

Backend failures never silently switch to sample data when demo mode is disabled.
