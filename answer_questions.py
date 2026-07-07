#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path

from common import call_claude_json, load_resume_text, resolve_profile, resume_dir

SYSTEM_PROMPT = """You are helping a real candidate draft answers to a job application's custom questions.

Rules:
- Never fabricate employers, job titles, dates, skills, or accomplishments. Only use what is present in the candidate's resume.
- Write answers in the first person, grounded in specific, real experience from the resume.
- If a question specifies a word or character limit (e.g. "[150 words]" or "max 500 characters"), stay strictly under it. If no limit is given, keep answers to roughly 100-150 words.
- If the resume doesn't clearly support a good answer to a question, still draft the best honest answer you can, and add a note flagging what the candidate should personalize or verify. Otherwise leave note as null.
- Respond with JSON matching the provided schema.
"""

ANSWERS_SCHEMA = {
    "type": "object",
    "properties": {
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "answer": {"type": "string"},
                    "note": {"type": ["string", "null"]},
                },
                "required": ["question", "answer", "note"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["answers"],
    "additionalProperties": False,
}


def parse_questions_text(text: str) -> list:
    """One question per line; blank lines and #-comments are ignored."""
    questions = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if not questions:
        raise ValueError("No questions found (need at least one non-comment line).")
    return questions


def parse_questions(path: Path) -> list:
    if not path.exists():
        raise FileNotFoundError(f"Questions file not found: {path}")
    try:
        return parse_questions_text(path.read_text(encoding="utf-8"))
    except ValueError:
        raise ValueError(f"No questions found in {path}")


def build_user_content(resume_text: str, job_text: str, questions: list) -> str:
    numbered = "\n".join(f"{i + 1}. {q}" for i, q in enumerate(questions))
    return (
        f"CANDIDATE'S RESUME:\n{resume_text}\n\n"
        f"JOB LISTING:\n{job_text}\n\n"
        f"APPLICATION QUESTIONS (answer each one, respecting any [N words] limit):\n{numbered}"
    )


def render_answers_text(data: dict) -> str:
    lines = []
    for item in data["answers"]:
        lines.append(f"Q: {item['question']}")
        lines.append(f"A: {item['answer']}")
        if item.get("note"):
            lines.append(f"[Note: {item['note']}]")
        lines.append("")
    return "\n".join(lines)


def generate_answers(profile: str, job_listing_path, questions: list, output) -> Path:
    """Draft answers and write them to `output`. Returns the output path.

    `questions` is a list of question strings (use parse_questions/_text to build
    it). Shared by the CLI and the web app; raises FileNotFoundError/ValueError on
    bad inputs and RuntimeError on a missing API key — callers handle those.
    """
    resume_text = load_resume_text(resolve_profile(profile))
    job_text = load_resume_text(job_listing_path)

    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    data = call_claude_json(
        SYSTEM_PROMPT,
        build_user_content(resume_text, job_text, questions),
        ANSWERS_SCHEMA,
        max_tokens=4000,
    )
    output_path.write_text(render_answers_text(data), encoding="utf-8")
    return output_path


def main():
    parser = argparse.ArgumentParser(description="Draft answers to a job application's custom questions.")
    parser.add_argument("--profile", required=True, help="Profile name (looks up profiles/<name>.md, .docx, or .txt)")
    parser.add_argument("job_listing_path", help="Path to the job listing text file")
    parser.add_argument("questions_path", help="Path to a text file with one question per line")
    parser.add_argument("-o", "--output", help="Output text path (default: resumes/<profile>/<job_listing_stem>/<questions_stem>_answers.txt)")
    args = parser.parse_args()

    try:
        questions = parse_questions(Path(args.questions_path))
        questions_stem = Path(args.questions_path).stem
        job_stem = Path(args.job_listing_path).stem
        output = args.output or resume_dir(args.profile, job_stem) / f"{questions_stem}_answers.txt"
        output_path = generate_answers(args.profile, args.job_listing_path, questions, output)
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    print(f"Draft answers written to {output_path}")


if __name__ == "__main__":
    main()
