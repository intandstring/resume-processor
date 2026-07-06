#!/usr/bin/env python3
"""SQLite tracking layer for the web UI.

The pipeline's *artifacts* (distilled listings, match files, PDFs) stay on disk
exactly as the CLIs write them. This module only holds the mutable *tracking*
state that doesn't live anywhere else yet: per (profile, slug) application
status and free-text notes. Rows are seeded from the match JSON that
add_job_listing.py produces, then mutated by the web UI.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path("app.db")

# Ordered pipeline stages. "Not started" is the implicit default for a freshly
# scored listing the user hasn't acted on.
STATUSES = ["Not started", "Applied", "Interviewing", "Offer", "Rejected"]


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    """Create the tracking table if it doesn't exist. Safe to call on every boot."""
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS job_applications (
                profile      TEXT NOT NULL,
                slug         TEXT NOT NULL,
                title        TEXT,
                company      TEXT,
                score        INTEGER,
                status       TEXT NOT NULL DEFAULT 'Not started',
                notes        TEXT NOT NULL DEFAULT '',
                applied_date TEXT,
                updated_at   TEXT NOT NULL,
                PRIMARY KEY (profile, slug)
            )
            """
        )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def upsert_from_match(profile: str, entry: dict) -> None:
    """Seed/refresh a tracking row from a match JSON entry.

    Keeps title/company/score in sync when a listing is re-scored, but never
    clobbers the user's status/notes/applied_date.
    """
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO job_applications (profile, slug, title, company, score, updated_at)
            VALUES (:profile, :slug, :title, :company, :score, :now)
            ON CONFLICT(profile, slug) DO UPDATE SET
                title = excluded.title,
                company = excluded.company,
                score = excluded.score
            """,
            {
                "profile": profile,
                "slug": entry["slug"],
                "title": entry.get("title"),
                "company": entry.get("company"),
                "score": entry.get("score"),
                "now": _now(),
            },
        )


def all_tracking(profile: str) -> dict[str, dict]:
    """Return {slug: row-as-dict} of tracking state for a profile."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM job_applications WHERE profile = ?", (profile,)
        ).fetchall()
    return {row["slug"]: dict(row) for row in rows}


def update_tracking(
    profile: str,
    slug: str,
    status: str | None = None,
    notes: str | None = None,
    applied_date: str | None = None,
) -> None:
    """Update whichever tracking fields are provided (None = leave unchanged)."""
    if status is not None and status not in STATUSES:
        raise ValueError(f"Unknown status '{status}' (expected one of {STATUSES})")

    sets, params = [], {"profile": profile, "slug": slug, "now": _now()}
    if status is not None:
        sets.append("status = :status")
        params["status"] = status
    if notes is not None:
        sets.append("notes = :notes")
        params["notes"] = notes
    if applied_date is not None:
        sets.append("applied_date = :applied_date")
        params["applied_date"] = applied_date
    sets.append("updated_at = :now")

    with get_conn() as conn:
        conn.execute(
            f"UPDATE job_applications SET {', '.join(sets)} WHERE profile = :profile AND slug = :slug",
            params,
        )
