# NOESIS backend setup

## Install

From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
python -m backend.main
```

Default address: `http://localhost:8000`.

`backend/main.py` loads `backend/.env` directly, so the commands above work even when the process is started from the repository root.

## Environment

```env
HOST=0.0.0.0
PORT=8000
FRONTEND_ORIGINS=http://localhost:3000
GITHUB_TOKEN=
BOB_MODE=local
BOB_CLI_COMMAND=bob
BOB_API_ENDPOINT=
BOB_API_KEY=
```

Use a GitHub token for higher API limits. `BOB_MODE=local` does not require IBM credentials.

## Endpoints

### Start

```bash
curl -X POST http://localhost:8000/api/analyze \
  -H "Content-Type: application/json" \
  -d '{"repo_url":"https://github.com/owner/repository"}'
```

### Progress

```bash
curl http://localhost:8000/api/analyze/<session_id>/progress
```

A failed session returns `status: "failed"` and an `error` field.

### Result

```bash
curl http://localhost:8000/api/analyze/<session_id>/result
```

The result is available only after the session reaches `completed`.

### Health

```bash
curl http://localhost:8000/api/health
```

## Local engine scope

The deterministic engine analyzes repository structure and naming signals. It is not a full AST/SAST scanner. It therefore describes absent evidence as **not observed** rather than asserting a vulnerability that has not been confirmed from source code.
