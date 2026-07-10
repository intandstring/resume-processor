#!/usr/bin/env python3
import argparse
import re
import sys
from collections import Counter
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer

from common import (
    ACCENT_COLOR,
    BASE_FONT,
    BASE_FONT_BOLD,
    MUTED_COLOR,
    RULE_COLOR,
    STOPWORDS,
    call_claude_json,
    load_resume_text,
    pdf_text,
    register_fonts,
    resolve_profile,
    resume_dir,
    term_token_spans,
)

SYSTEM_PROMPT = """You are an expert resume writer helping a real candidate tailor their resume to a specific job listing.

Rules:
- Never fabricate employers, job titles, dates, skills, or accomplishments. Only use what is present in the candidate's original resume.
- You may reorder, re-word, and re-emphasize real material to better match the job listing's terminology and priorities.
- Within each role, reorder bullets so the ones most relevant to this job listing come first.
- Mirror the job listing's terminology only where it is genuinely supported by the candidate's real experience.
- If the job listing wants something the resume doesn't clearly demonstrate, note it in gap_notes instead of inventing it.
- projects and certifications: fill these only from projects/certifications actually present in the candidate's resume (return empty arrays otherwise — never invent any). Include a project only when it strengthens the case for this specific job.
- contact_line: carry over the candidate's real links (LinkedIn, GitHub, portfolio) if the resume has them.
- education_first: set true only when the candidate is a recent graduate (roughly under 2 years of work experience) or their education is clearly their strongest credential for this job; otherwise false, so their experience leads.

Length and formatting (this renders to a single-column, ATS-parseable PDF):
- Target a one-page resume for candidates with under ~10 years of experience, two pages otherwise. Drop or trim the least relevant real bullets to fit rather than padding.
- Keep each bullet to 1-2 lines. Start every bullet with a strong past-tense action verb and quantify impact where the candidate's real experience supports it (never invent numbers).
- Keep the summary to 2-3 sentences focused on this job listing.
- Respond with the tailored resume as JSON matching the provided schema.

Language:
- Write in the same language as the candidate's resume. When that language is
  Chinese, use Traditional Chinese characters (繁體中文) throughout — never
  Simplified. Do not translate content into another language.
"""

RESUME_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "contact_line": {"type": "string"},
        "summary": {"type": "string"},
        "skills": {"type": "array", "items": {"type": "string"}},
        "experience": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "company": {"type": "string"},
                    "dates": {"type": "string"},
                    "bullets": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["title", "company", "dates", "bullets"],
                "additionalProperties": False,
            },
        },
        "projects": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "dates": {"type": "string"},
                    "bullets": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "dates", "bullets"],
                "additionalProperties": False,
            },
        },
        "certifications": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "issuer": {"type": "string"},
                    "date": {"type": "string"},
                },
                "required": ["name", "issuer", "date"],
                "additionalProperties": False,
            },
        },
        "education": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "degree": {"type": "string"},
                    "institution": {"type": "string"},
                    "dates": {"type": "string"},
                },
                "required": ["degree", "institution", "dates"],
                "additionalProperties": False,
            },
        },
        "education_first": {
            "type": "boolean",
            "description": "True only for recent graduates or when education is the strongest credential; controls whether Education renders above Experience.",
        },
        "gap_notes": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "name", "contact_line", "summary", "skills", "experience", "projects",
        "certifications", "education", "education_first", "gap_notes",
    ],
    "additionalProperties": False,
}


def build_user_content(resume_text: str, job_text: str) -> str:
    return (
        f"CANDIDATE'S MASTER RESUME:\n{resume_text}\n\n"
        f"JOB LISTING:\n{job_text}\n\n"
        "Produce a tailored version of this resume for this job listing."
    )


def _styles() -> dict:
    """ParagraphStyles for the resume, using the bundled Unicode fonts."""
    accent = HexColor(ACCENT_COLOR)
    muted = HexColor(MUTED_COLOR)
    name = ParagraphStyle(
        "ResumeName", fontName=BASE_FONT_BOLD, fontSize=22, leading=25,
        textColor=accent, spaceAfter=2, alignment=TA_LEFT,
    )
    contact = ParagraphStyle(
        "Contact", fontName=BASE_FONT, fontSize=9.5, leading=13,
        textColor=muted, spaceAfter=4,
    )
    heading = ParagraphStyle(
        "SectionHeading", fontName=BASE_FONT_BOLD, fontSize=11.5, leading=14,
        textColor=accent, spaceBefore=13, spaceAfter=3,
    )
    body = ParagraphStyle(
        "Body", fontName=BASE_FONT, fontSize=10, leading=14, spaceAfter=2,
    )
    job = ParagraphStyle(
        "JobHeader", fontName=BASE_FONT, fontSize=10.5, leading=14, spaceBefore=6,
    )
    bullet = ParagraphStyle(
        "Bullet", fontName=BASE_FONT, fontSize=10, leading=13.5,
        leftIndent=13, bulletIndent=2, spaceAfter=2, textColor=HexColor("#222222"),
    )
    return {"name": name, "contact": contact, "heading": heading,
            "body": body, "job": job, "bullet": bullet}


def _section(title: str, style: ParagraphStyle) -> list:
    """A section heading followed by a thin accent rule."""
    return [
        Paragraph(title.upper(), style),
        HRFlowable(width="100%", thickness=0.75, color=HexColor(RULE_COLOR),
                   spaceBefore=1, spaceAfter=5),
    ]


def render_pdf(data: dict, output_path: Path) -> None:
    register_fonts()
    s = _styles()

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=letter,
        title=f"{data.get('name', 'Resume')} — Resume",
        topMargin=0.55 * inch,
        bottomMargin=0.55 * inch,
        leftMargin=0.7 * inch,
        rightMargin=0.7 * inch,
    )

    story = [
        Paragraph(pdf_text(data["name"], bold=True), s["name"]),
        Paragraph(pdf_text(data["contact_line"]), s["contact"]),
    ]

    def education_section() -> list:
        out = _section("Education", s["heading"])
        for edu in data["education"]:
            line = f"<b>{pdf_text(edu['degree'], bold=True)}</b>, {pdf_text(edu['institution'])}"
            if edu.get("dates"):
                line += f' &nbsp;·&nbsp; <font color="{MUTED_COLOR}">{pdf_text(edu["dates"])}</font>'
            out.append(Paragraph(line, s["body"]))
        return out

    # Section order: Summary, Experience, Projects, Skills, Certifications,
    # Education last — recruiters expect experience right below the summary.
    # Education moves up top only when the model flags a recent grad
    # (education_first), where it's the strongest credential.
    story += _section("Professional Summary", s["heading"])
    story.append(Paragraph(pdf_text(data["summary"]), s["body"]))

    education_first = bool(data.get("education_first")) and data.get("education")
    if education_first:
        story += education_section()

    if data.get("experience"):
        story += _section("Experience", s["heading"])
        for job in data["experience"]:
            header = f"<b>{pdf_text(job['title'], bold=True)}</b>, {pdf_text(job['company'])}"
            if job.get("dates"):
                header += f' &nbsp;·&nbsp; <font color="{MUTED_COLOR}">{pdf_text(job["dates"])}</font>'
            story.append(Paragraph(header, s["job"]))
            for b in job.get("bullets", []):
                story.append(Paragraph(pdf_text(b), s["bullet"], bulletText="•"))
            story.append(Spacer(1, 4))

    if data.get("projects"):
        story += _section("Projects", s["heading"])
        for proj in data["projects"]:
            header = f"<b>{pdf_text(proj['name'], bold=True)}</b>"
            if proj.get("dates"):
                header += f' &nbsp;·&nbsp; <font color="{MUTED_COLOR}">{pdf_text(proj["dates"])}</font>'
            story.append(Paragraph(header, s["job"]))
            for b in proj.get("bullets", []):
                story.append(Paragraph(pdf_text(b), s["bullet"], bulletText="•"))
            story.append(Spacer(1, 4))

    if data.get("skills"):
        story += _section("Skills", s["heading"])
        story.append(Paragraph(" · ".join(pdf_text(sk) for sk in data["skills"]), s["body"]))

    if data.get("certifications"):
        story += _section("Certifications", s["heading"])
        for cert in data["certifications"]:
            line = f"<b>{pdf_text(cert['name'], bold=True)}</b>"
            if cert.get("issuer"):
                line += f", {pdf_text(cert['issuer'])}"
            if cert.get("date"):
                line += f' &nbsp;·&nbsp; <font color="{MUTED_COLOR}">{pdf_text(cert["date"])}</font>'
            story.append(Paragraph(line, s["body"]))

    if data.get("education") and not education_first:
        story += education_section()

    doc.build(story)


# --- Post-generation checks (deterministic, no API calls) ------------------
# Two verifications of what the model + renderer actually produced:
#   1. keyword coverage — which important listing terms never made it into the
#      tailored resume (recruiters and ATS filters search by keyword);
#   2. PDF round-trip — extract the PDF's text back out with pypdf and confirm
#      the fields an ATS must parse (name, employers, titles) survive, plus
#      the real page count (the length target is otherwise prompt-only).
# These produce review warnings for a human, never automatic edits — adding a
# missing keyword is only legitimate if the candidate's real experience
# supports it.

# Structural lines in a distilled listing that aren't resume keywords: bold
# metadata labels (**Company:** …), fully-bold taglines, and subheadings.
_LABEL_LINE_RE = re.compile(r"^\*\*[^\n*]+:\*\*.*$", re.MULTILINE)
_BOLD_LINE_RE = re.compile(r"^\*\*[^\n*]+\*\*\s*$", re.MULTILINE)
_SUBHEADING_RE = re.compile(r"^#{2,}\s.*$", re.MULTILINE)
_H1_MARK_RE = re.compile(r"^#\s+", re.MULTILINE)  # keep the title text itself
_COMPANY_RE = re.compile(r"^\*\*Company:\*\*\s*(.+)$", re.MULTILINE | re.IGNORECASE)


def _resume_haystack(data) -> str:
    """Every string in the tailored-resume JSON, flattened for term lookups."""
    if isinstance(data, str):
        return data
    if isinstance(data, dict):
        return " ".join(_resume_haystack(v) for v in data.values())
    if isinstance(data, list):
        return " ".join(_resume_haystack(v) for v in data)
    return ""


def _contains_term(haystack: str, term: str) -> bool:
    return re.search(
        rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", haystack, re.IGNORECASE
    ) is not None


def _looks_skill_like(display: str) -> bool:
    """Heuristic: token shapes that usually mean a technology/proper noun."""
    return (
        any(ch.isdigit() for ch in display)
        or any(ch in "+#./-" for ch in display)               # C++, CI/CD, xxl-job
        or (display.isupper() and len(display) >= 2)          # SQL, AWS, CI
        or any(ch.isupper() for ch in display[1:])            # PostgreSQL, GraphQL
    )


def _mid_sentence(text: str, start: int) -> bool:
    """Whether the token at `start` sits mid-sentence (so its capitalization is
    a proper-noun signal, not just a sentence/bullet-start capital)."""
    i = start - 1
    while i >= 0 and text[i] in " \t":
        i -= 1
    if i < 0 or text[i] == "\n":
        return False
    ch = text[i]
    return ch.islower() or ch.isdigit() or ch in ",/)&:"


def keyword_coverage(job_text: str, data: dict, limit: int = 15) -> list[str]:
    """Important listing terms missing from the tailored resume.

    Candidate keywords are terms shaped like technologies (C++, K8s, GraphQL),
    words capitalized mid-sentence (proper nouns: Kafka, Redis), or plain words
    the listing repeats 3+ times. Shape/proper-noun hits sort before
    frequency-only ones. Heuristic by design — the output is a review list,
    not a to-do list.
    """
    company = _COMPANY_RE.search(job_text)
    company_terms = {tok.lower() for tok, _ in term_token_spans(company.group(1))} if company else set()
    body = _LABEL_LINE_RE.sub("", job_text)
    body = _BOLD_LINE_RE.sub("", body)
    body = _SUBHEADING_RE.sub("", body)
    body = _H1_MARK_RE.sub("", body)

    counts: Counter = Counter()
    displays: dict[str, str] = {}
    proper: set[str] = set()  # capitalized somewhere mid-sentence
    skill_like: set[str] = set()

    for tok, start in term_token_spans(body):
        norm = tok.lower()
        if norm in STOPWORDS or norm in company_terms:
            continue
        counts[norm] += 1
        if norm not in displays or (displays[norm].islower() and not tok.islower()):
            displays[norm] = tok
        if tok[0].isupper() and _mid_sentence(body, start):
            proper.add(norm)
        if _looks_skill_like(tok):
            skill_like.add(norm)

    shaped = skill_like | proper
    candidates = [norm for norm in counts if norm in shaped or counts[norm] >= 3]
    haystack = _resume_haystack(data)
    missing = [norm for norm in candidates if not _contains_term(haystack, norm)]
    missing.sort(key=lambda n: (n not in shaped, -counts[n], n))
    return [displays[n] for n in missing[:limit]]


def pdf_roundtrip_report(pdf_path: Path, data: dict) -> tuple[int, list[str]]:
    """(page_count, warnings) from re-extracting the rendered PDF's text.

    Verifies the fields an ATS has to parse actually survive text extraction —
    the exact failure "ATS-friendly" is meant to prevent.
    """
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    extracted = re.sub(r"\s+", " ", " ".join(page.extract_text() or "" for page in reader.pages)).lower()

    fields = [("name", data.get("name", ""))]
    for job in data.get("experience", []):
        fields += [("job title", job["title"]), ("employer", job["company"])]
    for proj in data.get("projects", []):
        fields.append(("project name", proj["name"]))
    for cert in data.get("certifications", []):
        fields.append(("certification", cert["name"]))
    for edu in data.get("education", []):
        fields += [("degree", edu["degree"]), ("institution", edu["institution"])]

    warnings = []
    for label, value in fields:
        needle = re.sub(r"\s+", " ", value).strip().lower()
        if needle and needle not in extracted:
            warnings.append(
                f"{label} '{value}' did not survive PDF text extraction — an ATS may not see it"
            )
    return len(reader.pages), warnings


def run_resume_checks(pdf_path: Path, data: dict, job_text: str) -> dict:
    """All deterministic post-generation checks, as one report dict."""
    page_count, ats_warnings = pdf_roundtrip_report(pdf_path, data)
    if page_count > 2:
        ats_warnings.insert(0, f"resume is {page_count} pages — the target is 1-2")
    return {
        "page_count": page_count,
        "ats_warnings": ats_warnings,
        "missing_keywords": keyword_coverage(job_text, data),
    }


def generate_resume(profile: str, job_listing_path, output=None) -> tuple[Path, list, dict]:
    """Generate a tailored resume PDF. Returns (output_path, gap_notes, checks).

    `checks` is run_resume_checks()'s report: real page count, ATS round-trip
    warnings, and listing keywords the tailored resume never mentions.

    Shared by the CLI and the web app. Raises FileNotFoundError/ValueError on
    bad inputs and RuntimeError on a missing API key — callers handle those.
    """
    resume_text = load_resume_text(resolve_profile(profile))
    job_text = load_resume_text(job_listing_path)

    job_stem = Path(job_listing_path).stem
    output_path = Path(output) if output else resume_dir(profile, job_stem) / "resume.pdf"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # max_tokens is a cap, not a spend — 8000 gives a dense two-page resume
    # headroom without costing anything extra.
    data = call_claude_json(
        SYSTEM_PROMPT, build_user_content(resume_text, job_text), RESUME_SCHEMA, max_tokens=8000
    )
    render_pdf(data, output_path)
    checks = run_resume_checks(output_path, data, job_text)
    return output_path, data.get("gap_notes", []), checks


def main():
    parser = argparse.ArgumentParser(description="Generate a tailored, ATS-friendly resume PDF for a job listing.")
    parser.add_argument("--profile", required=True, help="Profile name (looks up profiles/<name>.md, .docx, or .txt)")
    parser.add_argument("job_listing_path", help="Path to the job listing text file")
    parser.add_argument("-o", "--output", help="Output PDF path (default: resumes/<profile>/<job_listing_stem>/resume.pdf)")
    args = parser.parse_args()

    try:
        output_path, gap_notes, checks = generate_resume(args.profile, args.job_listing_path, args.output)
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    pages = checks["page_count"]
    print(f"Tailored resume written to {output_path} ({pages} page{'s' if pages != 1 else ''})")
    if gap_notes:
        print("\nGaps between this job listing and your resume (review before applying):")
        for note in gap_notes:
            print(f"  - {note}")
    if checks["ats_warnings"]:
        print("\nATS-parseability warnings:")
        for warning in checks["ats_warnings"]:
            print(f"  - {warning}")
    if checks["missing_keywords"]:
        print(
            "\nListing keywords not in the tailored resume "
            "(work one in only if your real experience supports it):"
        )
        print("  " + ", ".join(checks["missing_keywords"]))


if __name__ == "__main__":
    main()
