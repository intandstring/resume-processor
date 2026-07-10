#!/usr/bin/env python3
"""Minimal Flask UI over the resume-tailor pipeline (Phase 1).

Read-only over the pipeline's artifacts (ranked matches, profile markdown) plus
a mutable tracking layer (status + notes) backed by SQLite via tracker.py.

No Claude/network calls happen here — generating resumes/cover letters/answers
is Phase 2. Run locally only:

    flask --app app run        # http://127.0.0.1:5000
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)

import tracker
from common import (
    EMPLOYMENT_TYPES,
    WORK_ARRANGEMENTS,
    load_goals,
    resume_dir,
    save_goals,
)
from add_job_listing import add_listing, is_url
from answer_questions import generate_answers, parse_questions_text
from cover_letter import TONE_GUIDANCE, generate_cover_letter
from gap_report import load_gap_trends
from rank_jobs import load_ranked
from tailor import generate_resume

app = Flask(__name__)
# Only used to sign flash-message cookies for this local single-user tool.
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "dev-local-only")
tracker.init_db()

PROFILES_DIR = Path("profiles")
PROFILE_EXTS = (".md", ".docx", ".txt")
JOB_LISTINGS_DIR = Path("job_listings")


def list_profiles() -> list[str]:
    names = set()
    for ext in PROFILE_EXTS:
        for p in PROFILES_DIR.glob(f"*{ext}"):
            names.add(p.stem)
    return sorted(names)


def profile_file(profile: str) -> Path | None:
    for ext in PROFILE_EXTS:
        candidate = PROFILES_DIR / f"{profile}{ext}"
        if candidate.exists():
            return candidate
    return None


def require_profile(profile: str) -> None:
    if profile not in list_profiles():
        abort(404)


def listing_path(slug: str) -> Path:
    return JOB_LISTINGS_DIR / f"{slug}.md"


def match_for(profile: str, slug: str) -> dict | None:
    p = resume_dir(profile, slug) / "match.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


# Generated artifacts a slug can have, in display order: (filename, human label).
DOC_KINDS = [
    ("resume.pdf", "Tailored résumé"),
    ("cover_letter.pdf", "Cover letter"),
    ("answers.txt", "Question answers"),
]


def existing_docs(profile: str, slug: str) -> list[dict]:
    docs = []
    d = resume_dir(profile, slug)
    for name, label in DOC_KINDS:
        if (d / name).exists():
            # `filename` is the slug-relative subpath the download route serves.
            docs.append({"label": label, "filename": f"{slug}/{name}", "name": name})
    return docs


@app.route("/")
def index():
    return render_template("index.html", profiles=list_profiles())


@app.route("/<profile>/jobs")
def jobs(profile: str):
    if profile not in list_profiles():
        abort(404)

    matches = load_ranked(profile)
    # Seed/refresh tracking rows from the latest scores, then merge.
    for entry in matches:
        tracker.upsert_from_match(profile, entry)
    tracking = tracker.all_tracking(profile)

    rows = []
    for entry in matches:
        t = tracking.get(entry["slug"], {})
        rows.append(
            {
                **entry,
                "status": t.get("status", "Not started"),
                "notes": t.get("notes", ""),
                "applied_date": t.get("applied_date"),
            }
        )
    return render_template(
        "jobs.html", profile=profile, rows=rows, statuses=tracker.STATUSES
    )


@app.route("/<profile>/jobs/add", methods=["POST"])
def add_job(profile: str):
    """Fetch, distill, and score a single job listing URL (spends API credits).

    Web intake accepts URLs only; the CLI still handles local files. Reuses the
    add_job_listing.py core rather than reimplementing the pipeline.
    """
    require_profile(profile)
    source = (request.form.get("url") or "").strip()
    force = bool(request.form.get("force"))
    if not is_url(source):
        flash("Enter a job listing URL starting with http:// or https://", "error")
        return redirect(url_for("jobs", profile=profile))
    try:
        result = add_listing(profile, source, force=force)
        flash(
            f"Added: {result['title']} — {result['company']} "
            f"(match {result['score']}/100)",
            "success",
        )
        return redirect(url_for("job_detail", profile=profile, slug=result["slug"]))
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        flash(str(e), "error")
        return redirect(url_for("jobs", profile=profile))


@app.route("/<profile>/jobs/<slug>/track", methods=["POST"])
def track(profile: str, slug: str):
    if profile not in list_profiles():
        abort(404)
    tracker.update_tracking(
        profile,
        slug,
        status=request.form.get("status"),
        notes=request.form.get("notes"),
        applied_date=request.form.get("applied_date") or None,
    )
    # Return to wherever the form was submitted from (jobs table or detail page).
    # Only honor a local relative path, so this can't be used as an open redirect.
    nxt = request.form.get("next", "")
    if nxt.startswith("/") and not nxt.startswith("//"):
        return redirect(nxt)
    return redirect(url_for("jobs", profile=profile))


@app.route("/<profile>/jobs/<slug>")
def job_detail(profile: str, slug: str):
    require_profile(profile)
    jl_path = listing_path(slug)
    if not jl_path.exists():
        abort(404)

    match = match_for(profile, slug)
    tracking = tracker.all_tracking(profile).get(slug, {})
    match_md_path = resume_dir(profile, slug) / "match.md"
    return render_template(
        "detail.html",
        profile=profile,
        slug=slug,
        match=match,
        status=tracking.get("status", "Not started"),
        notes=tracking.get("notes", ""),
        applied_date=tracking.get("applied_date"),
        statuses=tracker.STATUSES,
        tones=list(TONE_GUIDANCE),
        listing_md=jl_path.read_text(encoding="utf-8"),
        match_md=match_md_path.read_text(encoding="utf-8") if match_md_path.exists() else "",
        docs=existing_docs(profile, slug),
    )


@app.route("/<profile>/jobs/<slug>/generate/resume", methods=["POST"])
def gen_resume(profile: str, slug: str):
    require_profile(profile)
    try:
        path, gaps, checks = generate_resume(profile, listing_path(slug))
        flash(f"Résumé generated: {path.name} ({checks['page_count']} pp.)", "success")
        for note in gaps:
            flash(f"Gap to review: {note}", "gap")
        for warning in checks["ats_warnings"]:
            flash(f"ATS check: {warning}", "gap")
        if checks["missing_keywords"]:
            flash(
                "Listing keywords not in the résumé (add only if your real "
                "experience supports them): " + ", ".join(checks["missing_keywords"]),
                "gap",
            )
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        flash(str(e), "error")
    return redirect(url_for("job_detail", profile=profile, slug=slug))


@app.route("/<profile>/jobs/<slug>/generate/cover-letter", methods=["POST"])
def gen_cover_letter(profile: str, slug: str):
    require_profile(profile)
    tone = request.form.get("tone", "professional")
    try:
        path = generate_cover_letter(profile, listing_path(slug), tone=tone)
        flash(f"Cover letter generated: {path.name}", "success")
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        flash(str(e), "error")
    return redirect(url_for("job_detail", profile=profile, slug=slug))


@app.route("/<profile>/jobs/<slug>/generate/answers", methods=["POST"])
def gen_answers(profile: str, slug: str):
    require_profile(profile)
    try:
        questions = parse_questions_text(request.form.get("questions", ""))
        output = resume_dir(profile, slug) / "answers.txt"
        path = generate_answers(profile, listing_path(slug), questions, output)
        flash(f"Answers drafted: {path.name}", "success")
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        flash(str(e), "error")
    return redirect(url_for("job_detail", profile=profile, slug=slug))


@app.route("/<profile>/files/<path:filename>")
def download(profile: str, filename: str):
    require_profile(profile)
    # send_from_directory rejects path-traversal (../) against the resolved dir.
    directory = (Path("resumes") / profile).resolve()
    return send_from_directory(directory, filename)


@app.route("/<profile>/gaps")
def gap_report_view(profile: str):
    """Gap themes recurring across this profile's scored listings. No API calls."""
    require_profile(profile)
    return render_template("gaps.html", profile=profile, report=load_gap_trends(profile))


@app.route("/<profile>/goals", methods=["GET", "POST"])
def goals_view(profile: str):
    """View/edit a profile's job-type goals (the create+edit path for the sidecar).

    GET renders a structured form (prefilled if profiles/<profile>.goals.json
    exists); POST validates via common.save_goals and writes it. No API calls.
    """
    require_profile(profile)

    if request.method == "POST":
        # Each arrangement carries a priority rank (blank = not acceptable);
        # sort the chosen ones by rank to build the ordered preference list.
        ranked = []
        for arr in WORK_ARRANGEMENTS:
            raw = (request.form.get(f"rank_{arr}") or "").strip()
            if raw.isdigit():
                ranked.append((int(raw), arr))
        ranked.sort(key=lambda t: (t[0], WORK_ARRANGEMENTS.index(t[1])))
        data = {
            "employment_type": request.form.get("employment_type", ""),
            "arrangement_preference": [arr for _, arr in ranked],
            "notes": (request.form.get("notes") or "").strip(),
        }
        try:
            save_goals(profile, data)
            flash("Goals saved.", "success")
        except ValueError as e:
            flash(str(e), "error")
        return redirect(url_for("goals_view", profile=profile))

    try:
        goals = load_goals(profile)
    except ValueError as e:
        flash(str(e), "error")
        goals = None
    prefs = goals["arrangement_preference"] if goals else []
    return render_template(
        "goals.html",
        profile=profile,
        employment_type=goals["employment_type"] if goals else "",
        employment_types=EMPLOYMENT_TYPES,
        arrangements=WORK_ARRANGEMENTS,
        ranks={arr: prefs.index(arr) + 1 for arr in prefs},
        notes=goals["notes"] if goals else "",
        exists=goals is not None,
    )


@app.route("/<profile>/profile", methods=["GET", "POST"])
def profile_view(profile: str):
    path = profile_file(profile)
    if path is None:
        abort(404)

    editable = path.suffix.lower() in (".md", ".txt")
    if request.method == "POST":
        if not editable:
            abort(400, "Only .md/.txt profiles are editable here.")
        path.write_text(request.form.get("content", ""), encoding="utf-8")
        return redirect(url_for("profile_view", profile=profile))

    content = path.read_text(encoding="utf-8") if editable else ""
    return render_template(
        "profile.html", profile=profile, content=content, editable=editable, filename=path.name
    )


if __name__ == "__main__":
    app.run(debug=True)
