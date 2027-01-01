from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from contextlib import asynccontextmanager
from contextlib import closing
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field


DB_PATH = Path(os.getenv("EVIDENCEX_DB", Path(__file__).resolve().parents[1] / "evidencex.db"))


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def initialize() -> None:
    with closing(connect()) as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS sources (
              id TEXT PRIMARY KEY, name TEXT NOT NULL, content TEXT NOT NULL,
              content_hash TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
              revision INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS claims (
              id TEXT PRIMARY KEY, subject TEXT NOT NULL, statement TEXT NOT NULL,
              status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
              evidence_verified INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS evidence (
              id TEXT PRIMARY KEY, claim_id TEXT NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
              source_id TEXT NOT NULL REFERENCES sources(id), source_name TEXT NOT NULL,
              source_hash TEXT NOT NULL, quote TEXT NOT NULL, location TEXT,
              captured_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS history (
              id INTEGER PRIMARY KEY AUTOINCREMENT, claim_id TEXT NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
              status TEXT NOT NULL, detail TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS contradictions (
              id TEXT PRIMARY KEY, claim_a TEXT NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
              claim_b TEXT NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
              certainty TEXT NOT NULL, explanation TEXT NOT NULL, updated_at TEXT NOT NULL,
              UNIQUE(claim_a, claim_b)
            );
            """
        )
        claim_columns = {r["name"] for r in db.execute("PRAGMA table_info(claims)")}
        if "evidence_verified" not in claim_columns:
            db.execute("ALTER TABLE claims ADD COLUMN evidence_verified INTEGER NOT NULL DEFAULT 0")
        db.commit()


class Status(StrEnum):
    VERIFIED = "VERIFIED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    STALE = "STALE"
    CONTRADICTED = "CONTRADICTED"
    UNSUPPORTED = "UNSUPPORTED"


class SourceCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: Annotated[str, Field(min_length=1, max_length=200)]
    content: Annotated[str, Field(min_length=1, max_length=1_000_000)]


class SourceUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    content: Annotated[str, Field(min_length=1, max_length=1_000_000)]


class EvidenceInput(BaseModel):
    source_id: Annotated[str, Field(min_length=1)]
    quote: Annotated[str, Field(min_length=1)]
    location: str | None = Field(default=None, max_length=300)


class ClaimCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    subject: Annotated[str, Field(min_length=1, max_length=200)]
    statement: Annotated[str, Field(min_length=1, max_length=1000)]
    evidence: Annotated[list[EvidenceInput], Field(min_length=1, max_length=30)]


class RevalidateInput(BaseModel):
    """Optional refreshed passages keyed to an existing evidence source."""
    quotes: dict[str, str] = Field(default_factory=dict)


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize()
    yield


app = FastAPI(title="EVIDENCE-X", version="0.1.0", description="Evidence provenance and claim revalidation API.", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("EVIDENCEX_CORS", "http://localhost:5173").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


def rowdict(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


def add_history(db: sqlite3.Connection, claim_id: str, status: str, detail: str) -> None:
    db.execute(
        "INSERT INTO history(claim_id,status,detail,created_at) VALUES(?,?,?,?)",
        (claim_id, status, detail, now()),
    )
    db.execute("UPDATE claims SET status=?, updated_at=? WHERE id=?", (status, now(), claim_id))


def get_claim(db: sqlite3.Connection, claim_id: str) -> dict:
    claim = rowdict(db.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone())
    if not claim:
        raise HTTPException(404, "Claim not found")
    claim["evidence"] = [
        dict(r) for r in db.execute(
            "SELECT e.*, s.content AS current_content, s.content_hash AS current_hash, s.revision "
            "FROM evidence e JOIN sources s ON e.source_id=s.id WHERE e.claim_id=? ORDER BY e.captured_at",
            (claim_id,),
        )
    ]
    claim["history"] = [
        dict(r) for r in db.execute("SELECT * FROM history WHERE claim_id=? ORDER BY id", (claim_id,))
    ]
    claim["contradictions"] = [
        dict(r) for r in db.execute(
            """SELECT c.*, CASE WHEN claim_a=? THEN claim_b ELSE claim_a END AS other_claim_id
               FROM contradictions c WHERE claim_a=? OR claim_b=? ORDER BY updated_at DESC""",
            (claim_id, claim_id, claim_id),
        )
    ]
    return claim


def normalized(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split())


def rule_check(statement: str, source_content: str, quote: str) -> tuple[bool, str]:
    """Conservative deterministic check: exact quote presence and statement containment."""
    source_n, quote_n, claim_n = map(normalized, (source_content, quote, statement))
    if not quote_n or quote_n not in source_n:
        return False, "The cited passage is not present in the current source revision."
    if claim_n not in normalized(quote):
        return False, "The cited passage exists, but does not contain the complete claim statement."
    return True, "The complete claim statement appears in the cited passage of the current source revision."


def conflict_reason(a: dict, b: dict) -> tuple[str, str] | None:
    if normalized(a["subject"]) != normalized(b["subject"]):
        return None
    nums_a = re.findall(r"\d+(?:\.\d+)?", a["statement"])
    nums_b = re.findall(r"\d+(?:\.\d+)?", b["statement"])
    if nums_a and nums_b and nums_a != nums_b:
        return "confirmed", f"Both claims concern “{a['subject']}” but state different numeric values ({', '.join(nums_a)} vs. {', '.join(nums_b)})."
    opposing = ((" supports ", " does not support "), (" enabled ", " disabled "))
    sa, sb = f" {normalized(a['statement'])} ", f" {normalized(b['statement'])} "
    if any(x in sa and y in sb or y in sa and x in sb for x, y in opposing):
        return "potential", f"The claims concern “{a['subject']}” and use opposing language; review the context to confirm."
    return None


def refresh_contradictions(db: sqlite3.Connection, claim_id: str) -> None:
    target = rowdict(db.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone())
    if not target:
        return
    others = db.execute(
        "SELECT * FROM claims WHERE id<>? AND lower(trim(subject))=lower(trim(?))",
        (claim_id, target["subject"]),
    ).fetchall()
    for item in others:
        other = dict(item)
        result = conflict_reason(target, other)
        ids = sorted((claim_id, other["id"]))
        if result:
            certainty, explanation = result
            if certainty == "confirmed":
                checks = [
                    bool(db.execute("SELECT evidence_verified FROM claims WHERE id=?", (candidate["id"],)).fetchone()[0])
                    for candidate in (target, other)
                ]
                if not all(checks):
                    certainty = "potential"
            db.execute(
                """INSERT INTO contradictions(id,claim_a,claim_b,certainty,explanation,updated_at)
                   VALUES(?,?,?,?,?,?) ON CONFLICT(claim_a,claim_b) DO UPDATE SET
                   certainty=excluded.certainty, explanation=excluded.explanation, updated_at=excluded.updated_at""",
                (str(uuid4()), *ids, certainty, explanation, now()),
            )
            if certainty == "confirmed":
                for cid in ids:
                    current_status = db.execute("SELECT status FROM claims WHERE id=?", (cid,)).fetchone()[0]
                    if current_status != Status.CONTRADICTED:
                        add_history(db, cid, Status.CONTRADICTED, explanation)
            else:
                for cid in ids:
                    lift_contradiction(db, cid, "Conflict is potential because not all claims currently pass source verification.")
        else:
            db.execute("DELETE FROM contradictions WHERE claim_a=? AND claim_b=?", ids)
            for cid in ids:
                lift_contradiction(db, cid, "Confirmed conflict no longer applies to the current evidence.")


def lift_contradiction(db: sqlite3.Connection, claim_id: str, detail: str) -> None:
    current = db.execute("SELECT status,evidence_verified FROM claims WHERE id=?", (claim_id,)).fetchone()
    if current and current["status"] == Status.CONTRADICTED:
        next_status = Status.VERIFIED if current["evidence_verified"] else Status.NEEDS_REVIEW
        add_history(db, claim_id, next_status, detail)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": "evidence-x"}


@app.post("/api/sources", status_code=201)
def create_source(payload: SourceCreate) -> dict:
    sid, timestamp = str(uuid4()), now()
    with closing(connect()) as db:
        db.execute(
            "INSERT INTO sources VALUES(?,?,?,?,?,?,1)",
            (sid, payload.name, payload.content, digest(payload.content), timestamp, timestamp),
        )
        db.commit()
        return rowdict(db.execute("SELECT * FROM sources WHERE id=?", (sid,)).fetchone())  # type: ignore[return-value]


@app.get("/api/sources")
def list_sources() -> list[dict]:
    with closing(connect()) as db:
        return [dict(r) for r in db.execute(
            """SELECT s.*, COUNT(DISTINCT e.claim_id) AS linked_claims FROM sources s
               LEFT JOIN evidence e ON e.source_id=s.id GROUP BY s.id ORDER BY s.updated_at DESC"""
        )]


@app.put("/api/sources/{source_id}")
def update_source(source_id: str, payload: SourceUpdate) -> dict:
    timestamp = now()
    with closing(connect()) as db:
        current = db.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
        if not current:
            raise HTTPException(404, "Source not found")
        new_hash = digest(payload.content)
        if new_hash != current["content_hash"]:
            db.execute(
                "UPDATE sources SET content=?,content_hash=?,updated_at=?,revision=revision+1 WHERE id=?",
                (payload.content, new_hash, timestamp, source_id),
            )
            claim_ids = [r["claim_id"] for r in db.execute(
                "SELECT DISTINCT claim_id FROM evidence WHERE source_id=?", (source_id,)
            )]
            for cid in claim_ids:
                add_history(db, cid, Status.STALE, f"Source “{current['name']}” changed; dependent evidence needs revalidation.")
                db.execute("UPDATE claims SET evidence_verified=0 WHERE id=?", (cid,))
            for cid in claim_ids:
                refresh_contradictions(db, cid)
        db.commit()
        return rowdict(db.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone())  # type: ignore[return-value]


@app.post("/api/claims", status_code=201)
def create_claim(payload: ClaimCreate) -> dict:
    cid, timestamp = str(uuid4()), now()
    with closing(connect()) as db:
        for item in payload.evidence:
            if not db.execute("SELECT 1 FROM sources WHERE id=?", (item.source_id,)).fetchone():
                raise HTTPException(422, f"Unknown source_id: {item.source_id}")
        db.execute(
            "INSERT INTO claims(id,subject,statement,status,created_at,updated_at) VALUES(?,?,?,?,?,?)",
            (cid, payload.subject, payload.statement, Status.NEEDS_REVIEW, timestamp, timestamp),
        )
        for item in payload.evidence:
            source = db.execute("SELECT * FROM sources WHERE id=?", (item.source_id,)).fetchone()
            db.execute(
                """INSERT INTO evidence(id,claim_id,source_id,source_name,source_hash,quote,location,captured_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (str(uuid4()), cid, source["id"], source["name"], source["content_hash"], item.quote, item.location, timestamp),
            )
        add_history(db, cid, Status.NEEDS_REVIEW, "Claim registered; no verification has been run.")
        db.commit()
        return get_claim(db, cid)


@app.get("/api/claims")
def list_claims(status: Status | None = None) -> list[dict]:
    with closing(connect()) as db:
        rows = db.execute(
            "SELECT * FROM claims WHERE (? IS NULL OR status=?) ORDER BY updated_at DESC",
            (status, status),
        ).fetchall()
        results = []
        for row in rows:
            c = dict(row)
            c["evidence_count"] = db.execute("SELECT COUNT(*) FROM evidence WHERE claim_id=?", (c["id"],)).fetchone()[0]
            c["source_names"] = [r[0] for r in db.execute(
                "SELECT DISTINCT source_name FROM evidence WHERE claim_id=?", (c["id"],)
            )]
            results.append(c)
        return results


@app.get("/api/claims/{claim_id}")
def claim_detail(claim_id: str) -> dict:
    with closing(connect()) as db:
        return get_claim(db, claim_id)


@app.get("/api/claims/{claim_id}/evidence")
def claim_evidence(claim_id: str) -> list[dict]:
    with closing(connect()) as db:
        if not db.execute("SELECT 1 FROM claims WHERE id=?", (claim_id,)).fetchone():
            raise HTTPException(404, "Claim not found")
        return get_claim(db, claim_id)["evidence"]


@app.post("/api/claims/{claim_id}/verify")
def verify_claim(claim_id: str) -> dict:
    return _verify(claim_id)


def _verify(claim_id: str) -> dict:
    with closing(connect()) as db:
        claim = rowdict(db.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone())
        if not claim:
            raise HTTPException(404, "Claim not found")
        evidences = db.execute(
            "SELECT e.*,s.content,s.content_hash AS current_hash FROM evidence e JOIN sources s ON s.id=e.source_id WHERE e.claim_id=?",
            (claim_id,),
        ).fetchall()
        if not evidences:
            result, explanation = Status.UNSUPPORTED, "No evidence is linked to this claim."
        else:
            changed = [e for e in evidences if e["source_hash"] != e["current_hash"]]
            if changed:
                result = Status.STALE
                explanation = "Source revision changed; refresh the evidence passage before verification."
            else:
                checks = [rule_check(claim["statement"], e["content"], e["quote"]) for e in evidences]
                passed = [x for x in checks if x[0]]
                if passed:
                    result, explanation = Status.VERIFIED, passed[0][1]
                elif all("not present" in x[1] for x in checks):
                    result, explanation = Status.UNSUPPORTED, "None of the cited passages appears in its current source."
                else:
                    result, explanation = Status.NEEDS_REVIEW, checks[0][1]
        add_history(db, claim_id, result, explanation)
        db.execute("UPDATE claims SET evidence_verified=? WHERE id=?", (int(result == Status.VERIFIED), claim_id))
        db.commit()
        refresh_contradictions(db, claim_id)
        db.commit()
        return get_claim(db, claim_id)


@app.post("/api/sources/{source_id}/revalidate")
def revalidate_source(source_id: str, payload: RevalidateInput | None = None) -> dict:
    payload = payload or RevalidateInput()
    with closing(connect()) as db:
        source = db.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
        if not source:
            raise HTTPException(404, "Source not found")
        rows = db.execute("SELECT DISTINCT claim_id FROM evidence WHERE source_id=?", (source_id,)).fetchall()
        claim_ids = [r["claim_id"] for r in rows]
        for cid, quote in payload.quotes.items():
            if not quote.strip():
                raise HTTPException(422, f"Refreshed quote for {cid} cannot be empty")
            if not db.execute("SELECT 1 FROM evidence WHERE claim_id=? AND source_id=?", (cid, source_id)).fetchone():
                raise HTTPException(422, f"Claim {cid} is not linked to source {source_id}")
            db.execute(
                "UPDATE evidence SET quote=?,source_hash=?,source_name=?,captured_at=? WHERE claim_id=? AND source_id=?",
                (quote, source["content_hash"], source["name"], now(), cid, source_id),
            )
        # Refresh hashes on untouched evidence too. Its quote will fail closed if no longer present.
        db.execute(
            "UPDATE evidence SET source_hash=?,source_name=?,captured_at=? WHERE source_id=?",
            (source["content_hash"], source["name"], now(), source_id),
        )
        db.commit()
    reviewed = [_verify(cid) for cid in claim_ids]
    with closing(connect()) as db:
        return {"source_id": source_id, "source_revision": source["revision"], "revalidated": reviewed}


@app.get("/api/contradictions")
def list_contradictions(
    certainty: Annotated[str | None, Query(pattern="^(confirmed|potential)$")] = None,
) -> list[dict]:
    with closing(connect()) as db:
        sql = """SELECT c.*, a.subject, a.statement AS statement_a, a.status AS status_a,
                 b.statement AS statement_b, b.status AS status_b
                 FROM contradictions c JOIN claims a ON a.id=c.claim_a JOIN claims b ON b.id=c.claim_b"""
        rows = db.execute(sql + (" WHERE certainty=?" if certainty else "") + " ORDER BY updated_at DESC",
                          (certainty,) if certainty else ()).fetchall()
        return [dict(r) for r in rows]


@app.get("/api/activity")
def activity(limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[dict]:
    with closing(connect()) as db:
        return [dict(r) for r in db.execute(
            """SELECT h.*, c.subject, c.statement FROM history h JOIN claims c ON c.id=h.claim_id
               ORDER BY h.id DESC LIMIT ?""", (limit,)
        )]


@app.get("/api/overview")
def overview() -> dict:
    with closing(connect()) as db:
        counts = {status.value: 0 for status in Status}
        for r in db.execute("SELECT status,COUNT(*) AS n FROM claims GROUP BY status"):
            counts[r["status"]] = r["n"]
        return {
            "total_claims": sum(counts.values()),
            "statuses": counts,
            "total_sources": db.execute("SELECT COUNT(*) FROM sources").fetchone()[0],
            "confirmed_contradictions": db.execute("SELECT COUNT(*) FROM contradictions WHERE certainty='confirmed'").fetchone()[0],
        }
