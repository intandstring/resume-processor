#!/usr/bin/env python3
import argparse
import sys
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
    call_claude_json,
    load_resume_text,
    pdf_text,
    register_fonts,
    resolve_profile,
    resume_dir,
)

SYSTEM_PROMPT = """You are an expert resume writer helping a real candidate tailor their resume to a specific job listing.

Rules:
- Never fabricate employers, job titles, dates, skills, or accomplishments. Only use what is present in the candidate's original resume.
- You may reorder, re-word, and re-emphasize real material to better match the job listing's terminology and priorities.
- Within each role, reorder bullets so the ones most relevant to this job listing come first.
- Mirror the job listing's terminology only where it is genuinely supported by the candidate's real experience.
- If the job listing wants something the resume doesn't clearly demonstrate, note it in gap_notes instead of inventing it.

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
        "gap_notes": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["name", "contact_line", "summary", "skills", "experience", "education", "gap_notes"],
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

    # Section order: Professional Summary, Education, Experience, Skills.
    story += _section("Professional Summary", s["heading"])
    story.append(Paragraph(pdf_text(data["summary"]), s["body"]))

    if data.get("education"):
        story += _section("Education", s["heading"])
        for edu in data["education"]:
            line = f"<b>{pdf_text(edu['degree'], bold=True)}</b>, {pdf_text(edu['institution'])}"
            if edu.get("dates"):
                line += f' &nbsp;·&nbsp; <font color="{MUTED_COLOR}">{pdf_text(edu["dates"])}</font>'
            story.append(Paragraph(line, s["body"]))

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

    if data.get("skills"):
        story += _section("Skills", s["heading"])
        story.append(Paragraph(" · ".join(pdf_text(sk) for sk in data["skills"]), s["body"]))

    doc.build(story)


def generate_resume(profile: str, job_listing_path, output=None) -> tuple[Path, list]:
    """Generate a tailored resume PDF. Returns (output_path, gap_notes).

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
    return output_path, data.get("gap_notes", [])


def main():
    parser = argparse.ArgumentParser(description="Generate a tailored, ATS-friendly resume PDF for a job listing.")
    parser.add_argument("--profile", required=True, help="Profile name (looks up profiles/<name>.md, .docx, or .txt)")
    parser.add_argument("job_listing_path", help="Path to the job listing text file")
    parser.add_argument("-o", "--output", help="Output PDF path (default: resumes/<profile>/<job_listing_stem>/resume.pdf)")
    args = parser.parse_args()

    try:
        output_path, gap_notes = generate_resume(args.profile, args.job_listing_path, args.output)
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    print(f"Tailored resume written to {output_path}")
    if gap_notes:
        print("\nGaps between this job listing and your resume (review before applying):")
        for note in gap_notes:
            print(f"  - {note}")


if __name__ == "__main__":
    main()
