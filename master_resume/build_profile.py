#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common import call_claude_text
from extract import SUPPORTED_EXTENSIONS, extract_text


def build_system_prompt(example: str) -> str:
    return (
        "You are helping a real candidate build a single master resume markdown file "
        "from multiple raw source documents (old resumes, LinkedIn exports, project "
        "write-ups, performance reviews, slide decks, etc.).\n\n"
        "Rules:\n"
        "- Never fabricate employers, titles, dates, skills, or accomplishments. Only "
        "include what is actually present in the source material.\n"
        "- Merge overlapping or duplicate information across sources. When two sources "
        "describe the same role or project differently, keep the most complete/detailed "
        "version and fold in any unique bullets from the other. If sources genuinely "
        "conflict (e.g. different dates for the same job), keep the most likely correct "
        "version and flag the conflict in the \"Notes for the tools\" section instead of "
        "silently guessing. Whenever you encounter any such conflict, you MUST include the "
        "\"## Notes for the tools\" section in the output and list the conflict there — that "
        "section is only optional when there are genuinely no conflicts to report.\n"
        "- Be exhaustive, not concise: this file is a master resume that a separate tool "
        "will later trim and reword per job listing. Include every real bullet, metric, "
        "skill, and detail from the sources, even ones that seem minor.\n"
        "- Output GitHub-flavored markdown following exactly this section order: "
        "# <Full Name>, ## Contact, ## Summary, ## Skills, ## Experience, ## Education, "
        "## Certifications / Other, ## Notes for the tools (optional).\n\n"
        "Use the same formatting conventions as this example:\n\n"
        f"{example}\n\n"
        "Respond with only the markdown content of the profile file, nothing else "
        "(no code fences, no commentary)."
    )


def build_user_content(sources: list[tuple[Path, str]]) -> str:
    parts = [f"--- SOURCE: {path.name} ---\n{text.strip()}" for path, text in sources]
    return "\n\n".join(parts)


def main():
    parser = argparse.ArgumentParser(
        description="Synthesize a master resume profiles/<name>.md from raw source "
        "documents (old resumes, LinkedIn exports, project decks, etc.)."
    )
    parser.add_argument("--name", required=True, help="Profile name; output is written to profiles/<name>.md")
    parser.add_argument(
        "--sources-dir",
        default="master_resume/sources",
        help="Directory of source documents to analyze (default: master_resume/sources)",
    )
    parser.add_argument("-o", "--output", help="Output path override (default: profiles/<name>.md)")
    args = parser.parse_args()

    sources_dir = Path(args.sources_dir)
    if not sources_dir.is_dir():
        print(f"Error: sources directory not found: {sources_dir}", file=sys.stderr)
        sys.exit(1)

    files = sorted(p for p in sources_dir.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS)
    if not files:
        print(f"Error: no supported source files ({', '.join(SUPPORTED_EXTENSIONS)}) found in {sources_dir}", file=sys.stderr)
        sys.exit(1)

    try:
        sources = [(path, extract_text(path)) for path in files]
        example = Path("profiles/example_profile.md").read_text(encoding="utf-8")
    except (FileNotFoundError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        # The profile is meant to be exhaustive; a long career can blow past
        # 8000 output tokens. max_tokens is a cap, not a spend, so 16000 is
        # free headroom (and stays under the non-streaming timeout ceiling).
        profile_md = call_claude_text(build_system_prompt(example), build_user_content(sources), max_tokens=16000)
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    output_path = Path(args.output) if args.output else Path("profiles") / f"{args.name}.md"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(profile_md, encoding="utf-8")

    print(f"Master profile written to {output_path}")
    print(f"Synthesized from {len(files)} source file(s): {', '.join(p.name for p in files)}")
    print("\nReview it carefully before using it with tailor.py / cover_letter.py / answer_questions.py.")


if __name__ == "__main__":
    main()
