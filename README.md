# NOESIS

**Nested Orchestration of Exploitability & Structure Insight System**

NOESIS is a repository-security analysis prototype built around a simple idea: a weakness matters differently depending on where it sits in the software architecture. The application ingests a public GitHub repository, maps structural security signals, builds an explainable risk breakdown, and presents a remediation-oriented report.


## Source intelligence view (v0.3.0)

NOESIS now combines repository structure with a bounded source-inspection pass. High-value files are selected from the GitHub tree, inspected for observable security signals, and connected through resolved local Python and JS/TS imports. The report distinguishes metadata-only nodes from source-inspected nodes and includes an evidence ledger plus entry-to-sensitive-sink review paths.

See `PASS3_BLUEPRINT.md` for the evidence hierarchy, selection limits and graph semantics. `PASS2_BLUEPRINT.md` remains the reference for the structural visualization layer.

## What it does

- maps architectural roles such as API, auth, data access, admin UI and integrations;
- ranks and fetches a bounded set of high-value source files;
- records source-level route, auth, validation, database, outbound-network, config, dangerous-execution and credential-like signals;
- redacts credential-like literals before evidence is serialized;
- resolves local Python and JS/TS imports into real repository graph edges;
- builds source-assisted entry-to-sink review paths and reports whether auth/validation signals were observed at the inspected entry file;
- ranks high-signal files and produces a five-factor exploitability score;
- generates a concise remediation queue;
- can run with the deterministic local engine, an IBM Bob CLI command, or a Bob-compatible HTTP endpoint.

### Important analysis boundary

NOESIS v0.3.0 is **source-assisted, not a full semantic analyzer**. It does not claim complete AST/control-flow/taint coverage. A missing auth or validation signal in an inspected entry file is still not proof that middleware or deeper validation does not exist. Import edges prove a local source relationship, not that a runtime path is always executed.

## Stack

- **Frontend:** Next.js 14, React 18, TypeScript, Tailwind CSS
- **Backend:** FastAPI, Pydantic, Requests
- **Repository ingestion:** GitHub REST API
- **Analysis sources:** local deterministic engine / IBM Bob CLI / HTTP integration

## Local setup

### 1. Backend

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
python -m backend.main
```

The backend listens on `http://localhost:8000` by default. Add `GITHUB_TOKEN` to `backend/.env` for a higher GitHub API rate limit.

### 2. Frontend

```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev
```

Open `http://localhost:3000`.

## Demo mode

For frontend-only development:

```env
NOESIS_DEMO_MODE=true
```

Demo mode is explicit. When it is disabled, backend failures return an error and are **not** replaced by a fake successful report.

## Request flow

```text
GitHub URL
   ↓
Next.js /api/analysis proxy
   ↓
FastAPI POST /api/analyze
   ↓
GitHub repository tree
   ↓
select + fetch high-value source blobs
   ↓
source evidence + local import resolution
   ↓
local engine / Bob source
   ↓
score + structured findings
   ↓
GET progress → GET result
   ↓
NOESIS report dashboard
```

## Backend endpoints

- `POST /api/analyze` — create an analysis session
- `GET /api/analyze/{session_id}/progress` — progress, logs and failure information
- `GET /api/analyze/{session_id}/result` — completed `AnalysisResult`
- `GET /api/health` — service health

## Risk model

The aggregate score uses five transparent factors:

| Factor | Weight |
| --- | ---: |
| Authentication | 24% |
| Authorization | 27% |
| Input validation | 20% |
| Data exposure | 19% |
| Dependency risk | 10% |

The local engine deliberately caps some structurally inferred factors. A path where validation or authentication is simply not observable should not be scored the same way as a source-confirmed exploit.

## IBM Bob modes

`BOB_MODE=local` uses the deterministic engine.

For CLI integration:

```env
BOB_MODE=cli
BOB_CLI_COMMAND=bob
```

For an HTTP integration:

```env
BOB_MODE=http
BOB_API_ENDPOINT=https://...
BOB_API_KEY=...
```

The integration expects structured JSON that can be normalized into architecture, entry points, data flows, privilege findings, suggestions and file risks.

## Current limitations

- public repositories, plus private repositories when `GITHUB_TOKEN` is authorized for them;
- in-memory analysis sessions disappear when the backend restarts;
- GitHub tree responses can be truncated for very large repositories, in which case the report is marked partial in the execution log;
- source inspection is regex/pattern based and does not yet provide full AST/control-flow/taint semantics;
- dependency risk is currently a baseline signal rather than a live CVE/SBOM scan;
- Bob integration depends on the available CLI or HTTP interface in the runtime environment.

## Validation

Backend modules can be syntax-checked with:

```bash
python -m py_compile backend/*.py
```

Frontend validation:

```bash
cd frontend
npm run build
```

## License

See `LICENSE`.
