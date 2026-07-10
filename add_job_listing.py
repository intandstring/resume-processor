#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from common import (
    DISTILL_MODEL,
    call_claude_json,
    compute_goal_fit,
    load_goals,
    load_resume_text,
    resolve_profile,
    resume_dir,
)

USER_AGENT = "Mozilla/5.0 (compatible; resume-tailor-bot/1.0)"
FETCH_TIMEOUT_SECONDS = 15
MAX_RESPONSE_BYTES = 3_000_000
MAX_EXTRACTED_CHARS = 15_000

DISTILL_SYSTEM_PROMPT = """You are helping a job seeker clean up a raw job posting into a well-structured markdown document.

Rules:
- The input text may be messy (scraped from a webpage, with navigation/ad/footer boilerplate mixed in). Extract only the actual job posting content.
- Reorganize into clear sections (e.g. responsibilities, requirements, nice-to-haves) but never invent requirements, responsibilities, or details that are not present in the source text.
- If the source text seems incomplete or garbled, distill what's actually there rather than guessing at what's missing.
- employment_type: the role's employment type — one of "full-time", "part-time", "contract", or "internship". Use "unknown" if the posting doesn't clearly state it; never guess.
- work_arrangement: where the work happens — one of "remote", "hybrid", or "on-site". Use "unknown" if the posting doesn't clearly state it; never guess.
- Respond with JSON matching the provided schema.
"""

DISTILL_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "company": {"type": "string"},
        "markdown": {"type": "string"},
        "employment_type": {
            "type": "string",
            "enum": ["full-time", "part-time", "contract", "internship", "unknown"],
        },
        "work_arrangement": {
            "type": "string",
            "enum": ["remote", "hybrid", "on-site", "unknown"],
        },
    },
    "required": ["title", "company", "markdown", "employment_type", "work_arrangement"],
    "additionalProperties": False,
}

SCORE_SYSTEM_PROMPT = """You are helping a job seeker assess how well their resume matches a specific job listing.

Rules:
- Judge fit honestly based only on what's in the candidate's resume and the job listing text. Don't be generous just to be encouraging.
- score is 0-100 and must be calibrated to these bands so scores are comparable across different listings:
  - 90-100: meets all core (must-have) requirements with direct, demonstrated evidence in the resume.
  - 70-89: meets most core requirements; only minor or nice-to-have gaps.
  - 50-69: meets some core requirements but has meaningful gaps on others.
  - 30-49: weak fit; misses several core requirements.
  - 0-29: largely unqualified for this role as written.
- matched_strengths should cite specific, real experience from the resume that maps to this job's requirements.
- gaps should call out requirements the resume doesn't clearly support. Be specific and honest instead of glossing over gaps.
- Respond with JSON matching the provided schema.
"""

MATCH_SCHEMA = {
    "type": "object",
    "properties": {
        "score": {"type": "integer", "description": "Fit score from 0 to 100."},
        "summary": {"type": "string"},
        "matched_strengths": {"type": "array", "items": {"type": "string"}},
        "gaps": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["score", "summary", "matched_strengths", "gaps"],
    "additionalProperties": False,
}


def is_url(source: str) -> bool:
    return source.startswith("http://") or source.startswith("https://")


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return slug[:60] or "job"


def slug_for_source(source: str) -> str:
    if is_url(source):
        parsed = urlparse(source)
        segment = Path(parsed.path).stem
        return slugify(segment or parsed.netloc)
    return slugify(Path(source).stem)


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)[:MAX_EXTRACTED_CHARS]


def fetch_url_text(url: str) -> str:
    try:
        response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=FETCH_TIMEOUT_SECONDS)
        response.raise_for_status()
    except requests.exceptions.Timeout:
        raise ValueError(
            f"Timed out fetching {url} after {FETCH_TIMEOUT_SECONDS}s — "
            "try saving the page and passing the .html file instead."
        )
    except requests.HTTPError:
        raise ValueError(f"Job listing page returned HTTP {response.status_code}.")
    except requests.exceptions.RequestException as e:
        raise ValueError(f"Failed to fetch URL: {e}")

    if len(response.content) > MAX_RESPONSE_BYTES:
        raise ValueError("Page too large to process (over 3MB).")

    content_type = response.headers.get("content-type", "")
    if "html" not in content_type.lower():
        raise ValueError(
            f"URL did not return HTML content (content-type: {content_type or 'unknown'}); "
            "save the page and pass the .html file instead."
        )

    return html_to_text(response.text)


def load_source_text(source: str) -> str:
    if is_url(source):
        return fetch_url_text(source)
    path = Path(source)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {source}")
    if path.suffix.lower() == ".html":
        return html_to_text(path.read_text(encoding="utf-8"))
    return load_resume_text(path)


FIT_LABELS = {"match": "✓ on-goal", "partial": "~ partial", "mismatch": "✗ off-goal"}


def render_match_markdown(data: dict, title: str, company: str, goal_fit: dict | None = None) -> str:
    lines = [
        f"# Match Score: {data['score']}/100",
        "",
        f"**{title}** — {company}",
        "",
        "## Summary",
        data["summary"],
        "",
        "## Matched Strengths",
    ]
    lines += [f"- {s}" for s in data["matched_strengths"]] or ["(none identified)"]
    lines += ["", "## Gaps"]
    lines += [f"- {g}" for g in data["gaps"]] or ["(none identified)"]
    if goal_fit:
        label = FIT_LABELS.get(goal_fit["fit"], goal_fit["fit"])
        lines += [
            "",
            "## Goal Fit",
            f"**{label}** — {goal_fit['reason']}",
            "",
            f"- Employment type: {goal_fit['listing_employment_type']}",
            f"- Work arrangement: {goal_fit['listing_work_arrangement']}",
        ]
    return "\n".join(lines) + "\n"


def _labeled_line(job_text: str, label: str) -> str:
    m = re.search(rf"^\*\*{re.escape(label)}:\*\*\s*(.+)$", job_text, re.MULTILINE)
    return m.group(1).strip() if m else ""


def metadata_from_markdown(job_text: str) -> dict:
    """Recover title/company/attributes from an already-distilled listing md.

    Listings distilled before employment type / work arrangement were captured
    won't carry those labeled lines; they default to "unknown".
    """
    first_line = job_text.splitlines()[0] if job_text.splitlines() else ""
    title = first_line[2:].strip() if first_line.startswith("# ") else "Unknown title"
    return {
        "title": title,
        "company": _labeled_line(job_text, "Company") or "Unknown company",
        "employment_type": _labeled_line(job_text, "Employment type") or "unknown",
        "work_arrangement": _labeled_line(job_text, "Work arrangement") or "unknown",
    }


def add_listing(profile: str, source: str, force: bool = False) -> dict:
    """Distill a job listing (URL or local file) and score it against a profile.

    Shared by the CLI and the web app. Reuses an existing job_listings/<slug>.md
    (skipping the fetch + distill call) unless force is passed; always re-scores.
    Returns a result dict with keys: slug, title, company, score,
    job_listing_path, match_md_path, match_json_path, reused.

    Raises FileNotFoundError/ValueError on bad inputs or fetch failures, and
    RuntimeError on a missing API key / API error — callers handle those.
    """
    slug = slug_for_source(source)
    job_listings_dir = Path("job_listings")
    job_listing_path = job_listings_dir / f"{slug}.md"

    profile_text = load_resume_text(resolve_profile(profile))
    # Load goals up front so a malformed goals file fails before the API calls.
    goals = load_goals(profile)

    reused = job_listing_path.exists() and not force
    if reused:
        job_text = load_resume_text(job_listing_path)
        meta = metadata_from_markdown(job_text)
        title, company = meta["title"], meta["company"]
        employment_type = meta["employment_type"]
        work_arrangement = meta["work_arrangement"]
    else:
        source_text = load_source_text(source)
        distilled = call_claude_json(
            DISTILL_SYSTEM_PROMPT,
            f"RAW JOB POSTING TEXT:\n{source_text}",
            DISTILL_SCHEMA,
            model=DISTILL_MODEL,
        )
        title, company = distilled["title"], distilled["company"]
        employment_type = distilled["employment_type"]
        work_arrangement = distilled["work_arrangement"]
        job_listings_dir.mkdir(parents=True, exist_ok=True)
        job_listing_path.write_text(
            f"# {title}\n\n"
            f"**Company:** {company}\n"
            f"**Employment type:** {employment_type}\n"
            f"**Work arrangement:** {work_arrangement}\n\n"
            f"{distilled['markdown']}\n",
            encoding="utf-8",
        )
        job_text = distilled["markdown"]

    try:
        match_data = call_claude_json(
            SCORE_SYSTEM_PROMPT,
            f"CANDIDATE'S RESUME:\n{profile_text}\n\nJOB LISTING:\n{job_text}",
            MATCH_SCHEMA,
        )
    except RuntimeError as e:
        # The listing markdown is already on disk; make that clear so a retry
        # (which reuses it) is cheaper.
        raise RuntimeError(f"Job listing saved to {job_listing_path}, but scoring failed: {e}")

    goal_fit = compute_goal_fit(goals, employment_type, work_arrangement) if goals else None

    match_dir = resume_dir(profile, slug)
    match_dir.mkdir(parents=True, exist_ok=True)
    match_md_path = match_dir / "match.md"
    match_json_path = match_dir / "match.json"

    match_md_path.write_text(
        render_match_markdown(match_data, title, company, goal_fit), encoding="utf-8"
    )
    match_json = {
        "slug": slug,
        "title": title,
        "company": company,
        "score": match_data["score"],
        # Full match detail so downstream reads (gap_report.py's cross-listing
        # trends) don't have to re-parse match.md. Older match.json files lack
        # these keys; gap_report falls back to match.md for them.
        "summary": match_data["summary"],
        "matched_strengths": match_data["matched_strengths"],
        "gaps": match_data["gaps"],
        "job_listing_path": str(job_listing_path),
    }
    if goal_fit:
        match_json["goal_fit"] = goal_fit
    match_json_path.write_text(json.dumps(match_json, indent=2), encoding="utf-8")

    return {
        "slug": slug,
        "title": title,
        "company": company,
        "score": match_data["score"],
        "goal_fit": goal_fit,
        "job_listing_path": job_listing_path,
        "match_md_path": match_md_path,
        "match_json_path": match_json_path,
        "reused": reused,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Distill a job listing (URL or local file) into markdown and score it against a profile."
    )
    parser.add_argument("--profile", required=True, help="Profile name (looks up profiles/<name>.md, .docx, or .txt)")
    parser.add_argument("source", help="Job listing URL, or path to a local .html/.txt/.md file")
    parser.add_argument(
        "--force", action="store_true", help="Re-fetch and re-distill even if the job listing was already saved"
    )
    args = parser.parse_args()

    try:
        result = add_listing(args.profile, args.source, force=args.force)
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if result["reused"]:
        print(f"Using existing {result['job_listing_path']} (pass --force to re-fetch)")
    else:
        print(f"Job listing saved to {result['job_listing_path']}")
    print(f"Match score ({result['score']}/100) written to {result['match_md_path']}")
    if result.get("goal_fit"):
        gf = result["goal_fit"]
        print(f"Goal fit: {FIT_LABELS.get(gf['fit'], gf['fit'])} — {gf['reason']}")


if __name__ == "__main__":
    main()
