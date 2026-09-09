# NOESIS frontend

Next.js 14 interface for the NOESIS repository-analysis console.

## Run locally

```bash
cp .env.example .env.local
npm install
npm run dev
```

The default proxy target is `http://localhost:8000`. Start the FastAPI backend from the repository root before launching a live scan.

For UI-only work, set `NOESIS_DEMO_MODE=true` in `.env.local`. Demo mode is explicit; a backend error will otherwise be shown as an error instead of being replaced by sample data.
