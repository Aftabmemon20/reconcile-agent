"""FastAPI backend serving precomputed reconciliation decisions and SQLite review actions (Phase 7).

Makes zero LLM calls at runtime so public demos cannot spend API credits.
Note: Free-tier hosting (e.g. Render) may wipe local SQLite on restart.
"""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import sqlite3
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

BACKEND_DIR = Path(__file__).resolve().parent
DATA_DIR = BACKEND_DIR / "data"
RESULTS_DIR = BACKEND_DIR / "results"
PDF_DIR = DATA_DIR / "pdfs"
DEFAULT_DB_PATH = Path(os.getenv("SQLITE_DB_PATH", str(BACKEND_DIR / "review_actions.db")))


class ReviewActionRequest(BaseModel):
    """Human reviewer action recorded in SQLite (never triggers payment)."""

    model_config = ConfigDict(extra="forbid")

    invoice_id: str
    action: Literal["approve", "hold", "wait_for_grn", "request_credit_note"]
    reviewer_note: str = Field(default="", max_length=1000)


class ReviewActionRecord(BaseModel):
    """Persisted review action with ISO 8601 UTC timestamp."""

    id: int
    invoice_id: str
    action: str
    reviewer_note: str
    timestamp: str


def _resolve_active_files() -> tuple[Path, Path, Path, str]:
    """Prefer holdout results/data when present, otherwise fall back to dev."""
    holdout_eval = RESULTS_DIR / "holdout_eval.json"
    holdout_dec = RESULTS_DIR / "holdout_v2_decisions.json"
    holdout_data = DATA_DIR / "holdout"
    if holdout_eval.exists() and holdout_dec.exists() and (holdout_data / "invoices.json").exists():
        return holdout_data, holdout_dec, holdout_eval, "holdout"

    return (
        DATA_DIR / "dev",
        RESULTS_DIR / "dev_v2_decisions.json",
        RESULTS_DIR / "dev_eval.json",
        "dev",
    )


def init_db(db_path: Path = DEFAULT_DB_PATH) -> None:
    """Create SQLite review_actions table if it does not exist."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS review_actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_id TEXT NOT NULL,
                action TEXT NOT NULL,
                reviewer_note TEXT NOT NULL,
                timestamp TEXT NOT NULL
            )
            """
        )
        conn.commit()


def _load_state() -> dict:
    data_dir, dec_path, eval_path, dataset_name = _resolve_active_files()
    invoices = json.loads((data_dir / "invoices.json").read_text(encoding="utf-8"))
    pos = json.loads((data_dir / "pos.json").read_text(encoding="utf-8"))
    grns = json.loads((data_dir / "grns.json").read_text(encoding="utf-8"))
    decisions = json.loads(dec_path.read_text(encoding="utf-8")) if dec_path.exists() else []
    eval_summary = json.loads(eval_path.read_text(encoding="utf-8")) if eval_path.exists() else {}
    pdf_smoke_path = RESULTS_DIR / "pdf_smoke_eval.json"
    pdf_smoke = json.loads(pdf_smoke_path.read_text(encoding="utf-8")) if pdf_smoke_path.exists() else None

    return {
        "dataset_name": dataset_name,
        "invoices_by_id": {inv["id"]: inv for inv in invoices},
        "pos_by_no": {po["po_no"]: po for po in pos},
        "grns_by_po": _group_grns(grns),
        "decisions_by_id": {d["invoice_id"]: d for d in decisions},
        "eval_summary": eval_summary,
        "pdf_smoke": pdf_smoke,
    }


def _group_grns(grns: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for g in grns:
        grouped.setdefault(g["po_no"], []).append(g)
    return grouped


def create_app(db_path: Optional[Path] = None) -> FastAPI:
    """Build FastAPI application with configurable SQLite path for testing."""
    active_db = db_path or DEFAULT_DB_PATH

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        init_db(active_db)
        yield

    app = FastAPI(
        title="3-Way Reconciliation Agent API (Synthetic Demo)",
        version="0.1.0",
        lifespan=lifespan,
    )

    cors_raw = os.getenv("CORS_ORIGINS", "*").strip()
    cors_origins = [o.strip() for o in cors_raw.split(",") if o.strip()] or ["*"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.db_path = active_db
    app.state.data = _load_state()

    def _latest_actions_by_invoice() -> dict[str, dict]:
        with sqlite3.connect(str(app.state.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT id, invoice_id, action, reviewer_note, timestamp FROM review_actions ORDER BY id DESC"
            ).fetchall()
        latest: dict[str, dict] = {}
        for row in rows:
            if row["invoice_id"] not in latest:
                latest[row["invoice_id"]] = dict(row)
        return latest

    @app.get("/health")
    def health() -> dict:
        return {
            "status": "ok",
            "dataset": app.state.data["dataset_name"],
            "synthetic_data": True,
            "llm_calls_enabled": False,
        }

    @app.get("/queue")
    def get_queue(include_all: bool = Query(default=False)) -> dict:
        decisions = app.state.data["decisions_by_id"]
        invoices = app.state.data["invoices_by_id"]
        latest_actions = _latest_actions_by_invoice()

        items = []
        for inv_id, dec in decisions.items():
            if not include_all and not dec.get("in_review_queue", False):
                continue
            inv = invoices.get(inv_id)
            if inv is None:
                continue
            items.append(
                {
                    "invoice_id": inv_id,
                    "invoice_no": inv["invoice_no"],
                    "brand": inv["brand"],
                    "supplier": inv["supplier"],
                    "po_no": inv.get("po_no"),
                    "date": inv["date"],
                    "as_of_date": inv["as_of_date"],
                    "total": inv["total"],
                    "decision": dec["decision"],
                    "money_at_risk": dec["money_at_risk"],
                    "reason_codes": dec.get("reason_codes", []),
                    "queue_reasons": dec.get("queue_reasons", []),
                    "in_review_queue": dec.get("in_review_queue", False),
                    "latest_review_action": latest_actions.get(inv_id),
                }
            )

        items.sort(key=lambda x: Decimal(str(x["money_at_risk"])), reverse=True)
        return {
            "dataset": app.state.data["dataset_name"],
            "synthetic_data": True,
            "count": len(items),
            "items": items,
        }

    @app.get("/invoice/{invoice_id}")
    def get_invoice(invoice_id: str) -> dict:
        inv = app.state.data["invoices_by_id"].get(invoice_id)
        if inv is None:
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")

        po_no = inv.get("po_no")
        po = app.state.data["pos_by_no"].get(po_no) if po_no else None
        grns = app.state.data["grns_by_po"].get(po_no, []) if po_no else []
        decision = app.state.data["decisions_by_id"].get(invoice_id)
        pdf_exists = (PDF_DIR / f"{invoice_id}.pdf").exists()

        with sqlite3.connect(str(app.state.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT id, invoice_id, action, reviewer_note, timestamp "
                "FROM review_actions WHERE invoice_id = ? ORDER BY id DESC",
                (invoice_id,),
            ).fetchall()
        history = [dict(r) for r in rows]

        return {
            "synthetic_data": True,
            "invoice": inv,
            "purchase_order": po,
            "grns": grns,
            "decision": decision,
            "pdf_url": f"/pdf/{invoice_id}" if pdf_exists else None,
            "review_history": history,
        }

    @app.post("/decision", response_model=ReviewActionRecord)
    def post_decision(payload: ReviewActionRequest) -> ReviewActionRecord:
        if payload.invoice_id not in app.state.data["invoices_by_id"]:
            raise HTTPException(status_code=404, detail=f"Invoice {payload.invoice_id} not found")

        ts = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(str(app.state.db_path)) as conn:
            cur = conn.execute(
                "INSERT INTO review_actions (invoice_id, action, reviewer_note, timestamp) VALUES (?, ?, ?, ?)",
                (payload.invoice_id, payload.action, payload.reviewer_note, ts),
            )
            conn.commit()
            row_id = cur.lastrowid

        return ReviewActionRecord(
            id=int(row_id),
            invoice_id=payload.invoice_id,
            action=payload.action,
            reviewer_note=payload.reviewer_note,
            timestamp=ts,
        )

    @app.get("/eval")
    def get_eval() -> dict:
        summary = app.state.data["eval_summary"]
        return {
            "synthetic_data": True,
            "dataset": app.state.data["dataset_name"],
            **summary,
            "pdf_smoke": app.state.data.get("pdf_smoke"),
        }

    @app.get("/pdf/{invoice_id}")
    def get_pdf(invoice_id: str) -> FileResponse:
        pdf_path = PDF_DIR / f"{invoice_id}.pdf"
        if not pdf_path.exists():
            raise HTTPException(status_code=404, detail=f"PDF for {invoice_id} not found")
        return FileResponse(str(pdf_path), media_type="application/pdf", filename=pdf_path.name)

    return app


app = create_app()
