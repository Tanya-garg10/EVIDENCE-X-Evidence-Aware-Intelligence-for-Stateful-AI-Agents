# EVIDENCE-X

Evidence reliability and verification for stateful AI agents. EVIDENCE-X keeps claim evidence, source revisions, deterministic verification results, and status history in a small SQLite-backed service with a React dashboard.

## Features

- Source registry with SHA-256 content hashes and revisions.
- Claims linked to evidence passages from one or more sources.
- Deterministic verification: the cited passage must exist in the current source and contain the full claim statement.
- Source changes automatically mark dependent claims `STALE`; revalidation refreshes them.
- Numeric conflicts between claims are flagged as `potential`, then `confirmed` once both claims are verified.
- Append-only status history, shown in the dashboard.

## Requirements

- Python 3.11+
- Node.js 20+

## Run locally

Backend:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

API: `http://localhost:8000` (docs at `/docs`).

Frontend:

```bash
cd frontend
npm ci --include=dev
npm run dev
```

Dashboard: `http://localhost:5173`.

Optional settings: `EVIDENCEX_DB` (SQLite path), `EVIDENCEX_CORS` (allowed origins), `VITE_API_URL` (frontend API URL).

## Docker

```bash
docker compose up --build
```

Open `http://localhost:8080`. The MVP has no authentication, so don't expose it publicly as is.

## API

| Method and route | Behavior |
| --- | --- |
| `GET /api/health` | Service health |
| `GET /api/overview` | Claim-status and source totals |
| `POST /api/sources` | Register a source |
| `GET /api/sources` | List sources |
| `PUT /api/sources/{source_id}` | Update content; marks dependent claims stale |
| `POST /api/sources/{source_id}/revalidate` | Revalidate linked claims |
| `POST /api/claims` | Register a claim with evidence |
| `GET /api/claims` | List claims (`?status=VERIFIED`) |
| `GET /api/claims/{claim_id}` | Claim details and history |
| `GET /api/claims/{claim_id}/evidence` | Evidence with hash comparison |
| `POST /api/claims/{claim_id}/verify` | Run verification |
| `GET /api/contradictions` | Conflicts (`?certainty=confirmed`) |
| `GET /api/activity` | Recent history |

## Tests

```bash
cd backend
pytest -q
```

## Limitations

- Verification checks passage presence only. It doesn't judge whether a source is truthful.
- Conflict detection is simple and ignores units, dates and context.
- Sources are pasted text only. No URL fetching or file parsing.
- No authentication, multi-tenancy or multi-instance database support.

## License

MIT. See [LICENSE](LICENSE).
