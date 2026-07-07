#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from common import call_claude_json, load_resume_text, resolve_profile, resume_dir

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


def render_pdf(data: dict, output_path: Path) -> None:
    styles = getSampleStyleSheet()
    name_style = ParagraphStyle("ResumeName", parent=styles["Title"], fontSize=18, spaceAfter=2)
    contact_style = ParagraphStyle("Contact", parent=styles["Normal"], fontSize=10, spaceAfter=12)
    heading_style = ParagraphStyle("SectionHeading", parent=styles["Heading2"], spaceBefore=14, spaceAfter=6)
    body_style = styles["Normal"]
    bullet_style = ParagraphStyle("Bullet", parent=styles["Normal"], leftIndent=14, spaceAfter=2)

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=letter,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
    )

    story = [
        Paragraph(data["name"], name_style),
        Paragraph(data["contact_line"], contact_style),
        Paragraph("Summary", heading_style),
        Paragraph(data["summary"], body_style),
    ]

    if data.get("skills"):
        story.append(Paragraph("Skills", heading_style))
        story.append(Paragraph(", ".join(data["skills"]), body_style))

    if data.get("experience"):
        story.append(Paragraph("Experience", heading_style))
        for job in data["experience"]:
            story.append(Paragraph(f"<b>{job['title']}</b> — {job['company']} ({job['dates']})", body_style))
            for bullet in job.get("bullets", []):
                story.append(Paragraph(f"• {bullet}", bullet_style))
            story.append(Spacer(1, 6))

    if data.get("education"):
        story.append(Paragraph("Education", heading_style))
        for edu in data["education"]:
            story.append(Paragraph(f"{edu['degree']} — {edu['institution']} ({edu['dates']})", body_style))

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

    data = call_claude_json(SYSTEM_PROMPT, build_user_content(resume_text, job_text), RESUME_SCHEMA)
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
