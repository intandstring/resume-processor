#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate

from common import call_claude_text, load_resume_text, resolve_profile

TONE_GUIDANCE = {
    "professional": "Professional and polished, confident but not boastful.",
    "enthusiastic": "Genuinely enthusiastic and energetic, while staying credible.",
    "formal": "Formal and traditional, minimal contractions.",
    "conversational": "Warm and conversational, like talking to a future colleague.",
}

SYSTEM_PROMPT_TEMPLATE = """You are an expert cover letter writer helping a real candidate write a cover letter for a specific job listing.

Rules:
- Never fabricate employers, job titles, dates, skills, or accomplishments. Only use what is present in the candidate's resume.
- Be specific: reference real, concrete experience from the resume that connects to the job listing. Avoid generic filler.
- Write 250-400 words.
- Tone: {tone_guidance}
- Do not include a letterhead, date, or address block. Start directly with "Dear ..." and end with a sign-off and the candidate's name.
- Respond with only the letter text, nothing else (no preamble, no markdown).
"""


def build_user_content(resume_text: str, job_text: str) -> str:
    return f"CANDIDATE'S RESUME:\n{resume_text}\n\nJOB LISTING:\n{job_text}\n\nWrite the cover letter."


def render_pdf(letter_text: str, output_path: Path) -> None:
    styles = getSampleStyleSheet()
    body_style = ParagraphStyle("Body", parent=styles["Normal"], fontSize=11, leading=16, spaceAfter=12)

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=letter,
        topMargin=1 * inch,
        bottomMargin=1 * inch,
        leftMargin=1 * inch,
        rightMargin=1 * inch,
    )
    paragraphs = [p.strip() for p in letter_text.strip().split("\n\n") if p.strip()]
    story = [Paragraph(p.replace("\n", "<br/>"), body_style) for p in paragraphs]
    doc.build(story)


def main():
    parser = argparse.ArgumentParser(description="Generate a tailored cover letter PDF for a job listing.")
    parser.add_argument("--profile", required=True, help="Profile name (looks up profiles/<name>.md, .docx, or .txt)")
    parser.add_argument("job_listing_path", help="Path to the job listing text file")
    parser.add_argument("--tone", choices=list(TONE_GUIDANCE), default="professional", help="Letter tone (default: professional)")
    parser.add_argument("-o", "--output", help="Output PDF path (default: resumes/<profile>/<job_listing_stem>_cover_letter.pdf)")
    args = parser.parse_args()

    try:
        resume_text = load_resume_text(resolve_profile(args.profile))
        job_text = load_resume_text(args.job_listing_path)
    except (FileNotFoundError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    job_stem = Path(args.job_listing_path).stem
    output_path = Path(args.output) if args.output else Path("resumes") / args.profile / f"{job_stem}_cover_letter.pdf"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    system_prompt = SYSTEM_PROMPT_TEMPLATE.format(tone_guidance=TONE_GUIDANCE[args.tone])
    try:
        letter_text = call_claude_text(system_prompt, build_user_content(resume_text, job_text))
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    render_pdf(letter_text, output_path)
    print(f"Cover letter written to {output_path}")


if __name__ == "__main__":
    main()
