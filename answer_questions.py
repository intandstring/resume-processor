#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path

from common import call_claude_json, load_resume_text, resolve_profile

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


def parse_questions(path: Path) -> list:
    if not path.exists():
        raise FileNotFoundError(f"Questions file not found: {path}")
    questions = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        questions.append(line)
    if not questions:
        raise ValueError(f"No questions found in {path}")
    return questions


def build_user_content(resume_text: str, job_text: str, questions: list) -> str:
    numbered = "\n".join(f"{i + 1}. {q}" for i, q in enumerate(questions))
    return (
        f"CANDIDATE'S RESUME:\n{resume_text}\n\n"
        f"JOB LISTING:\n{job_text}\n\n"
        f"APPLICATION QUESTIONS (answer each one, respecting any [N words] limit):\n{numbered}"
    )


def main():
    parser = argparse.ArgumentParser(description="Draft answers to a job application's custom questions.")
    parser.add_argument("--profile", required=True, help="Profile name (looks up profiles/<name>.md, .docx, or .txt)")
    parser.add_argument("job_listing_path", help="Path to the job listing text file")
    parser.add_argument("questions_path", help="Path to a text file with one question per line")
    parser.add_argument("-o", "--output", help="Output text path (default: resumes/<profile>/<questions_stem>_answers.txt)")
    args = parser.parse_args()

    try:
        resume_text = load_resume_text(resolve_profile(args.profile))
        job_text = load_resume_text(args.job_listing_path)
        questions = parse_questions(Path(args.questions_path))
    except (FileNotFoundError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    questions_stem = Path(args.questions_path).stem
    output_path = Path(args.output) if args.output else Path("resumes") / args.profile / f"{questions_stem}_answers.txt"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        data = call_claude_json(
            SYSTEM_PROMPT,
            build_user_content(resume_text, job_text, questions),
            ANSWERS_SCHEMA,
            max_tokens=4000,
        )
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    lines = []
    for item in data["answers"]:
        lines.append(f"Q: {item['question']}")
        lines.append(f"A: {item['answer']}")
        if item.get("note"):
            lines.append(f"[Note: {item['note']}]")
        lines.append("")

    output_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Draft answers written to {output_path}")


if __name__ == "__main__":
    main()
