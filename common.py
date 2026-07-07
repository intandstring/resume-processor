import json
import os
from pathlib import Path

import anthropic
from docx import Document
from dotenv import load_dotenv

load_dotenv()

MODEL = "claude-opus-4-8"

RESUMES_DIR = Path("resumes")


def resume_dir(profile: str, slug: str) -> Path:
    """Per-listing output folder: resumes/<profile>/<slug>/.

    One folder per job listing keeps its match report, resume, cover letter, and
    answers grouped together instead of sharing a flat directory by filename
    prefix. Callers mkdir it (with parents=True) before writing.
    """
    return RESUMES_DIR / profile / slug


def extract_text_from_docx(path: Path) -> str:
    doc = Document(path)
    return "\n".join(p.text for p in doc.paragraphs)


def resolve_profile(name: str, profiles_dir: str = "profiles") -> Path:
    base = Path(profiles_dir)
    for ext in (".md", ".docx", ".txt"):
        candidate = base / f"{name}{ext}"
        if candidate.exists():
            return candidate
    raise FileNotFoundError(
        f"No profile named '{name}' found in {profiles_dir}/ "
        f"(looked for {name}.md, {name}.docx, {name}.txt)"
    )


def load_resume_text(path) -> str:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {path}")
    suffix = p.suffix.lower()
    if suffix == ".docx":
        return extract_text_from_docx(p)
    if suffix in (".txt", ".md"):
        return p.read_text(encoding="utf-8")
    raise ValueError(f"Unsupported file format: {suffix} (use .docx, .txt, or .md)")


def get_client() -> anthropic.Anthropic:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not set.\n"
            "Get a key from https://console.anthropic.com/ and either:\n"
            "  - add it to a .env file in the project root: ANTHROPIC_API_KEY=sk-ant-...\n"
            "  - or export it: export ANTHROPIC_API_KEY=sk-ant-..."
        )
    return anthropic.Anthropic()


def call_claude_json(system_prompt: str, user_content: str, schema: dict, max_tokens: int = 4000) -> dict:
    client = get_client()
    response = client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=system_prompt,
        output_config={"format": {"type": "json_schema", "schema": schema}},
        messages=[{"role": "user", "content": user_content}],
    )
    text = next(block.text for block in response.content if block.type == "text")
    return json.loads(text)


def call_claude_text(system_prompt: str, user_content: str, max_tokens: int = 2000) -> str:
    client = get_client()
    response = client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=system_prompt,
        messages=[{"role": "user", "content": user_content}],
    )
    return next(block.text for block in response.content if block.type == "text")
