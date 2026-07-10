#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate

from common import (
    BASE_FONT,
    call_claude_text,
    load_resume_text,
    pdf_text,
    register_fonts,
    resolve_profile,
    resume_dir,
)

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
- Address the letter to a named person only if the job listing actually names a contact; otherwise use "Dear Hiring Manager" or "Dear [Company] Team" — never invent a recipient's name.
- Write in the same language as the candidate's resume. When that language is Chinese, use Traditional Chinese characters (繁體中文) throughout — never Simplified.
- Respond with only the letter text, nothing else (no preamble, no markdown).
"""


def build_user_content(resume_text: str, job_text: str) -> str:
    return f"CANDIDATE'S RESUME:\n{resume_text}\n\nJOB LISTING:\n{job_text}\n\nWrite the cover letter."


def render_pdf(letter_text: str, output_path: Path) -> None:
    register_fonts()
    body_style = ParagraphStyle(
        "Body", fontName=BASE_FONT, fontSize=11, leading=16, spaceAfter=12,
    )

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=letter,
        topMargin=1 * inch,
        bottomMargin=1 * inch,
        leftMargin=1 * inch,
        rightMargin=1 * inch,
    )
    paragraphs = [p.strip() for p in letter_text.strip().split("\n\n") if p.strip()]
    # pdf_text() escapes each paragraph and CJK-tags it; re-insert line breaks after.
    story = [
        Paragraph(pdf_text(p).replace("\n", "<br/>"), body_style)
        for p in paragraphs
    ]
    doc.build(story)


def generate_cover_letter(profile: str, job_listing_path, tone: str = "professional", output=None) -> Path:
    """Generate a tailored cover letter PDF. Returns the output path.

    Shared by the CLI and the web app. Raises FileNotFoundError/ValueError on
    bad inputs and RuntimeError on a missing API key — callers handle those.
    """
    if tone not in TONE_GUIDANCE:
        raise ValueError(f"Unknown tone '{tone}' (expected one of {list(TONE_GUIDANCE)})")

    resume_text = load_resume_text(resolve_profile(profile))
    job_text = load_resume_text(job_listing_path)

    job_stem = Path(job_listing_path).stem
    output_path = Path(output) if output else resume_dir(profile, job_stem) / "cover_letter.pdf"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    system_prompt = SYSTEM_PROMPT_TEMPLATE.format(tone_guidance=TONE_GUIDANCE[tone])
    letter_text = call_claude_text(system_prompt, build_user_content(resume_text, job_text))
    render_pdf(letter_text, output_path)
    return output_path


def main():
    parser = argparse.ArgumentParser(description="Generate a tailored cover letter PDF for a job listing.")
    parser.add_argument("--profile", required=True, help="Profile name (looks up profiles/<name>.md, .docx, or .txt)")
    parser.add_argument("job_listing_path", help="Path to the job listing text file")
    parser.add_argument("--tone", choices=list(TONE_GUIDANCE), default="professional", help="Letter tone (default: professional)")
    parser.add_argument("-o", "--output", help="Output PDF path (default: resumes/<profile>/<job_listing_stem>/cover_letter.pdf)")
    args = parser.parse_args()

    try:
        output_path = generate_cover_letter(args.profile, args.job_listing_path, args.tone, args.output)
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    print(f"Cover letter written to {output_path}")


if __name__ == "__main__":
    main()
