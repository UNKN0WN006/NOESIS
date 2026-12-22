# v0.5.0 release validation

The release is a modification of the supplied v0.4.0 repository, not a replacement project. The original archive is unchanged.

## Executed checks

| Check | Result |
|---|---|
| Python unit and integration tests (`pytest -o addopts='' -q --ignore=backend/tests/e2e`) | 184 passed (169 existing + 15 new) |
| Frontend algorithm tests (`npm test`) | 10 passed |
| TypeScript application and test type-check (`npm run typecheck`) | Passed |
| Frontend production compilation (`npm run build`) | Passed |
| Browser fixture workflows (`NOESIS_OFFLINE_BROWSER=1 pytest -o addopts='' -q backend/tests/e2e`) | 8 passed |
| Five graph shapes, two sizes, exact results across memory budgets | Passed; see BENCHMARKS.md |
| Fresh screenshots (`python -m benchmarks.capture_v05`) | 7 captured from actual UI |

New backend tests cover coverage-aware comparisons, repeated evidence, identical blobs at distinct paths with relative imports, self-loops, exact batched and traversal reachability, lexer syntax cases, local trust boundary and source previews. The fixture pipeline exercises the bundled inventory-service repository. Browser tests run actual Chromium and application code, with network calls bridged into the real Starlette fixture API. Chromium's administrator policy blocked navigation to the local HTTP server, so the offline harness inlines a compiled CommonJS adaptation and styles instead of loading native ESM over HTTP. It does not verify network transport, the production browser CSP, or a live deployment.

## Build and supply chain

The frontend uses native ES modules emitted by TypeScript, with no runtime framework or bundler. The release includes `frontend/dist`, `package-lock.json`, pinned runtime Python requirements, GitHub Actions and Docker recipes. Local validation used already installed packages of the locked frontend versions. The npm registry could not be reached from the execution environment; a clean `npm ci`, fresh Python dependency installation, Docker build and hosted CI run remain unverified. The lockfile contains version pins and registry tarball integrity metadata; validate these in a clean installation before publication. No git commit, remote push or live deployment was performed.

## Outstanding limitations

- No live GitHub or IBM Bob integration test was performed in this environment.
- Live mode is for a trusted local user. There is no multi-user authentication or tenant isolation; do not publicly expose it. The demo uses only bundled fixtures and an ephemeral database. Deployment hardening and external review remain necessary before serving private client repositories.
- Source previews mask recognized secret patterns on a best-effort basis; they cannot guarantee the absence of secrets. No scanned code is executed.
- The JS/TS lexer has expanded coverage, but remains token-based, not a full semantic parser. Integration of a full parser is deferred.
- The memory target covers estimated closure allocations, not total RSS. Very low budgets can make exact traversal slow.
- Repeated identical evidence is matched by occurrence count, not stable per-statement identity across edits. Structural differences can still reflect inspection coverage.
- The new analytical palette and contrast improvements are not a formal accessibility certification.
- Historical development exports were reviewed with pattern and path checks and excluded from this package; this is not a comprehensive secret audit of the original archive or its Git history.

## Reproduce

Install `backend/requirements-dev.txt` and `backend/requirements-lock.txt` in a compatible Python environment. Run `npm ci`, `npm run typecheck`, `npm test`, `npm run build` inside `frontend`, then run `pytest` from the root with Playwright Chromium installed. The default browser suite exercises a real HTTP server. The offline mode is an additional constrained-environment check, not its substitute. Run `python -m benchmarks.run_v05` for graph benchmarks. Captured screenshots in `docs/screenshots/` were generated using the offline fixture harness, not image generation.
