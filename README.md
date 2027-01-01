# EVIDENCE-X

Evidence reliability and verification for stateful AI agents. EVIDENCE-X keeps claim evidence, source revisions, deterministic verification results, and status history in a small SQLite-backed service with a React dashboard.

> **Status:** functional MVP. The verification rules are intentionally deterministic and conservative; this is an audit aid, not a general-purpose fact checker.

## Why it complements Stateful Swarms

The upstream [`irys-stateful-swarms`](https://github.com/dl1683/irys-stateful-swarms) repository already has persistent claims, provenance, support links, cross-source reconciliation, defeasible closure, and source-drift measurement in Blackboard MCP. The v1.3.1 Blackboard `bb_record` accepts source IDs, quotes, locators, hashes, and claim links; `bb_check` measures grounding and stale sources. Those capabilities remain upstream's domain.

EVIDENCE-X adds a separate, directly usable service for applications that need:

- a small HTTP API and SQLite evidence ledger;
- revisioned source content with SHA-256 comparison;
- claim status and verification history visible in a dashboard;
- deterministic passage checks and numeric conflict review.

**Integration opportunity:** an adapter could mirror EVIDENCE-X source IDs, locators, hashes, and claim links into Blackboard `provenance` and `evidence_refs`, while leaving corpus indexing and investigation-loop control to upstream. That adapter is not implemented here, and this project has not been contributed to or merged into Stateful Swarms.

Upstream review performed against repository commit `101fb30` (`fix(blackboard-mcp): separate closed stale records into historical_stale_records (v1.3.1)`). At review time the repository had open issues and matching PRs #84–#86 concerning quote accent normalization, claim hydration, and DOCX ingestion fallback. None is a request for this standalone API/dashboard, so EVIDENCE-X does not overlap those changes.

## Features

- Source registry stores source name, content, content SHA-256, UTC timestamps, and monotonically increasing revision.
- Claims link to one or more evidence passages with source ID/name, captured hash, capture timestamp, and optional locator.
- Verification requires a current source hash, exact passage presence (whitespace and punctuation normalized), and the full claim statement inside the cited passage.
- Source changes automatically set dependent claims to `STALE`; revalidation refreshes hashes and optionally replaces cited passages before applying the same verification rules.
- Verification status changes append to a history table; the dashboard shows the trace from claim to source passage and hash.
- Same-subject numeric disagreements are `potential` until both claims pass verification, then become `confirmed` and mark the claims `CONTRADICTED`.
- Overview counts, source registry, claim explorer, contradiction review, and revalidation timeline are backed by API/database results.

## Requirements

- Python 3.11+
- Node.js 20+
- npm

## Run locally

In terminal 1:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

The API is at `http://localhost:8000`; interactive OpenAPI documentation is at `http://localhost:8000/docs`.

In terminal 2:

```bash
cd frontend
npm ci --include=dev
npm run dev
```

Open `http://localhost:5173`. The frontend uses `http://localhost:8000/api` by default. Set `VITE_API_URL` at frontend build time to use a different API origin.

SQLite defaults to `backend/evidencex.db`. Set `EVIDENCEX_DB` to change it. `EVIDENCEX_CORS` is a comma-separated list of allowed browser origins; the local default is `http://localhost:5173`.

## Run the end-to-end demo

Start the backend first, then in a third terminal:

```bash
cd backend
python3 scripts/demo.py
```

The script uses the live API and database. It registers a 10-integration source and claim, verifies it, registers and verifies a conflicting claim from a second source, edits the first source to 15 integrations, observes the original claim become stale, and revalidates with the updated passage. It then adds a fresh claim for the new source wording. Open the dashboard to inspect source revisions, conflict status, and each claim's verification history. Demo records are retained in the local SQLite database; remove the database to reset.

You can also perform each operation in the UI: add a source, create a claim, run **Verify claim**, edit a source, then use **Update passage and revalidate** on the stale claim.

## API

All request and response bodies are JSON.

| Method and route | Behavior |
| --- | --- |
| `GET /api/health` | Service health |
| `GET /api/overview` | Live claim-status and source totals |
| `POST /api/sources` | Register `{ "name", "content" }`; computes SHA-256 |
| `GET /api/sources` | List sources with revision and linked-claim counts |
| `PUT /api/sources/{source_id}` | Replace content; changed hash increments revision and marks dependent claims stale |
| `POST /api/sources/{source_id}/revalidate` | Revalidate linked claims; optional `{ "quotes": { "<claim_id>": "new passage" } }` |
| `POST /api/claims` | Register `{ "subject", "statement", "evidence": [{ "source_id", "quote", "location"? }] }` |
| `GET /api/claims` | List claims; optional `?status=VERIFIED` |
| `GET /api/claims/{claim_id}` | Claim, evidence chain, status history, and conflicts |
| `GET /api/claims/{claim_id}/evidence` | Evidence records with source content/hash comparison |
| `POST /api/claims/{claim_id}/verify` | Run deterministic verification and append history |
| `GET /api/contradictions` | Potential and confirmed conflict records; optional `?certainty=confirmed` |
| `GET /api/activity` | Recent verification/revalidation history |

Invalid request bodies, unknown sources, and missing resources return FastAPI validation errors or a meaningful `404`.

### Verification and contradiction rules

An evidence passage is eligible only if it appears in the current source revision and the normalized complete claim statement appears within that passage. If the source hash changed and the passage has not been refreshed, the claim remains stale. An absent passage yields `UNSUPPORTED`; a passage that exists but does not contain the full statement yields `NEEDS_REVIEW`. Matching evidence sets `VERIFIED` unless an active confirmed contradiction changes the displayed status to `CONTRADICTED`.

The contradiction detector groups claims by normalized subject and compares numeric values or a small set of opposing phrases. Numeric disagreement is `confirmed` only when both claims' passages independently pass the evidence rule. Otherwise it is `potential`. This deliberately limited detector does not infer semantic equivalence, units, dates, negation scope, or domain context.

## Architecture

```mermaid
flowchart LR
  UI[React + TypeScript dashboard] -->|HTTP JSON| API[FastAPI + Pydantic]
  API --> RULES[Deterministic verification and contradiction rules]
  API --> DB[(SQLite)]
  DB --> SRC[Sources and SHA-256 revisions]
  DB --> CLM[Claims and evidence links]
  DB --> HIST[Append-only status history]
  RULES -->|source changed| STALE[Mark dependent claims stale]
  STALE --> RECHECK[Revalidation with current passage]
  RECHECK --> HIST
```

The backend is isolated under `backend/app` and can be embedded behind another agent framework or called over HTTP. SQLite is appropriate for a single-instance MVP; multi-worker concurrent write throughput and tenant isolation are out of scope.

## Tests

```bash
cd backend
pip install -r requirements.txt
pytest -q
```

The suite covers source hashing and registration, claim/evidence linking, exact passage checks, source changes, stale marking, revalidation, contradiction certainty, validation failures, and missing-record errors.

## Dashboard and screenshots

The dashboard includes overview cards, searchable and filterable claims, a source registry with hashes/revisions, a claim-to-passage trace, status history, contradiction review, and source revalidation controls. It has loading/connection errors, empty states, and responsive layouts.

No screenshot is included yet. To capture one after starting the app, save a browser screenshot as `docs/screenshots/dashboard.png` and embed it here.

## Deploy with Docker

From the project root:

```bash
docker compose up --build
```

Open `http://localhost:8080`. The frontend container serves the built dashboard and proxies `/api` to FastAPI; Docker Compose keeps SQLite data in the `evidence-data` named volume. For a hosted deployment, terminate TLS at a reverse proxy, restrict CORS to the deployed dashboard origin, persist the volume, configure backups, and set deployment-level access control. The MVP does not include authentication or authorization, so do not expose it publicly without adding those controls.

## Known limitations

- Verification is exact and deterministic. It checks passage presence and full-statement containment; it does not establish that the source itself is authoritative or truthful.
- Numeric conflict detection is intentionally simple and does not normalize units, currencies, time periods, or context.
- The API stores pasted source text; URL fetching, file parsing, background watchers, and model-based semantic review are not implemented.
- Authentication, authorization, multi-tenancy, audit log tamper resistance, and multi-instance database deployment are not included.
- The browser dashboard requires network access to Google Fonts for the chosen typefaces; system sans-serif fonts remain the fallback.

## Three-minute hackathon demo

1. Start FastAPI and Vite using the commands above. Open the dashboard and show the empty state.
2. Run `python3 scripts/demo.py` from `backend`. Point out that the first claim passes exact passage verification, then a second source creates a numeric conflict.
3. Show the source edit incrementing the first document's revision and changing its hash; the original claim becomes `STALE`.
4. Revalidation refreshes the evidence passage against the new source. The old 10-integration statement no longer matches, so it cannot remain verified.
5. Show the new 15-integration claim, the conflicting evidence from the other source, the source-to-claim trace, and the saved status history in the dashboard.

## License

MIT. See [LICENSE](LICENSE).
