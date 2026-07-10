from __future__ import annotations

import json
import os
import re
from pathlib import Path

import anthropic
from docx import Document
from dotenv import load_dotenv

load_dotenv()

MODEL = "claude-opus-4-8"
# Distilling a scraped posting into markdown is mechanical extraction, not a
# judgment call — Haiku handles it well at ~1/5 the price of Opus. Everything
# judgment-heavy (scoring, tailoring, cover letters, answers, profile
# building) stays on MODEL.
DISTILL_MODEL = "claude-haiku-4-5"

RESUMES_DIR = Path("resumes")

# --- PDF fonts & styling -------------------------------------------------
# ReportLab's built-in fonts (Helvetica/Times) contain no CJK glyphs, so any
# Chinese/Japanese/Korean text renders blank. We bundle Unicode TrueType fonts
# in fonts/ and register them for every PDF: Noto Sans (Latin, with a real bold)
# plus Noto Sans TC (Traditional Chinese) for CJK. ReportLab subsets on embed,
# so output PDFs stay small regardless of the (large) CJK source font.
FONTS_DIR = Path(__file__).resolve().parent / "fonts"
BASE_FONT = "NotoSans"          # Latin body/regular
BASE_FONT_BOLD = "NotoSans-Bold"
CJK_FONT = "NotoSansTC"         # CJK fallback (Traditional Chinese, regular)
CJK_FONT_BOLD = "NotoSansTC-Bold"  # CJK bold (name, headings, job titles)

# Shared palette so resume/cover-letter PDFs look consistent.
ACCENT_COLOR = "#1F3A5F"        # deep navy for name + section headings
MUTED_COLOR = "#4A4A4A"         # secondary text (contact line, dates)
RULE_COLOR = "#B8C2D0"          # thin section-underline rules

_fonts_registered = False


def register_fonts() -> None:
    """Register the bundled Unicode fonts with ReportLab (idempotent).

    Call once before building any PDF. Sets up a NotoSans family so `<b>` maps
    to the real bold face, plus NotoSansSC for CJK glyphs.
    """
    global _fonts_registered
    if _fonts_registered:
        return
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.pdfmetrics import registerFontFamily
    from reportlab.pdfbase.ttfonts import TTFont

    pdfmetrics.registerFont(TTFont(BASE_FONT, str(FONTS_DIR / "NotoSans-Regular.ttf")))
    pdfmetrics.registerFont(TTFont(BASE_FONT_BOLD, str(FONTS_DIR / "NotoSans-Bold.ttf")))
    pdfmetrics.registerFont(TTFont(CJK_FONT, str(FONTS_DIR / "NotoSansTC-Regular.ttf")))
    pdfmetrics.registerFont(TTFont(CJK_FONT_BOLD, str(FONTS_DIR / "NotoSansTC-Bold.ttf")))
    # So a paragraph in either family can use <b>...</b> for bold runs.
    registerFontFamily(BASE_FONT, normal=BASE_FONT, bold=BASE_FONT_BOLD)
    registerFontFamily(CJK_FONT, normal=CJK_FONT, bold=CJK_FONT_BOLD)
    _fonts_registered = True


# CJK Unified + Ext-A, compatibility ideographs, CJK punctuation and full/half-
# width forms — the runs that must render in CJK_FONT rather than the Latin face.
_CJK_RE = re.compile(r"[　-〿㐀-䶿一-鿿豈-﫿＀-￯]+")


def _xml_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def pdf_text(text: str, bold: bool = False) -> str:
    """Make an untrusted string safe for a ReportLab Paragraph and CJK-aware.

    XML-escapes the text (so `&`, `<`, `>` in model output don't corrupt the
    markup) and wraps CJK runs in the CJK font so they actually render. Use this
    on every model-produced field before placing it into paragraph markup; build
    any intentional <b>/<br/> markup *around* the result.

    Pass ``bold=True`` when the field sits in a bold context (the name, section
    job titles) so CJK runs use the bold face — the Latin bold comes from the
    surrounding style/`<b>`, but CJK weight has to be selected by font here.
    """
    if not text:
        return ""
    cjk_font = CJK_FONT_BOLD if bold else CJK_FONT
    parts = []
    last = 0
    for m in _CJK_RE.finditer(text):
        parts.append(_xml_escape(text[last:m.start()]))
        parts.append(f'<font name="{cjk_font}">{_xml_escape(m.group())}</font>')
        last = m.end()
    parts.append(_xml_escape(text[last:]))
    return "".join(parts)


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


# --- Per-profile job-type goals ------------------------------------------
# A profile's *search goals* (what kind of job it's looking for) live in a
# sidecar next to the profile: profiles/<name>.goals.json. This is separate
# from qualification fit — it captures employment type and work-arrangement
# preference so a listing can be flagged as on- or off-goal without touching
# the honest 0-100 match score.
EMPLOYMENT_TYPES = ("part-time", "full-time", "contract", "either")
WORK_ARRANGEMENTS = ("remote", "hybrid", "on-site")


def goals_path(name: str, profiles_dir: str = "profiles") -> Path:
    """Path to a profile's goals sidecar: profiles/<name>.goals.json."""
    return Path(profiles_dir) / f"{name}.goals.json"


def _validate_goals(data, where) -> dict:
    """Validate/normalize a goals dict; raise ValueError on anything malformed."""
    if not isinstance(data, dict):
        raise ValueError(f"Goals in {where} must be a JSON object.")
    emp = data.get("employment_type")
    if emp not in EMPLOYMENT_TYPES:
        raise ValueError(
            f"Goals in {where}: employment_type must be one of "
            f"{list(EMPLOYMENT_TYPES)} (got {emp!r})."
        )
    prefs = data.get("arrangement_preference")
    if not isinstance(prefs, list) or not prefs:
        raise ValueError(
            f"Goals in {where}: arrangement_preference must be a non-empty list "
            f"of {list(WORK_ARRANGEMENTS)}."
        )
    bad = [p for p in prefs if p not in WORK_ARRANGEMENTS]
    if bad:
        raise ValueError(
            f"Goals in {where}: unknown arrangement(s) {bad}; "
            f"allowed: {list(WORK_ARRANGEMENTS)}."
        )
    if len(set(prefs)) != len(prefs):
        raise ValueError(f"Goals in {where}: arrangement_preference has duplicates.")
    notes = data.get("notes", "")
    if not isinstance(notes, str):
        raise ValueError(f"Goals in {where}: notes must be a string.")
    return {"employment_type": emp, "arrangement_preference": prefs, "notes": notes}


def load_goals(name: str, profiles_dir: str = "profiles") -> dict | None:
    """Load a profile's job-type goals, or None if no goals file exists.

    Validates the structured fields against the allowed value sets and raises
    ValueError on anything malformed (callers already catch ValueError).
    """
    path = goals_path(name, profiles_dir)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"Goals file {path} is not valid JSON: {e}")
    return _validate_goals(data, path)


def save_goals(name: str, data: dict, profiles_dir: str = "profiles") -> Path:
    """Validate and write a profile's goals sidecar; return the path.

    The single shared writer/validator for goals so the web UI (and any future
    CLI) can't produce a file load_goals would reject. Raises ValueError on bad
    input.
    """
    clean = _validate_goals(data, f"profile '{name}'")
    path = goals_path(name, profiles_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(clean, indent=2) + "\n", encoding="utf-8")
    return path


def compute_goal_fit(goals: dict, employment_type: str, work_arrangement: str) -> dict:
    """Compare a listing's attributes to a profile's goals (pure, no I/O).

    Returns {"fit": "match"|"partial"|"mismatch", "reason": str,
    "listing_employment_type": str, "listing_work_arrangement": str}. An
    "unknown" listing attribute softens to "partial" rather than "mismatch",
    since the listing just didn't say.
    """
    emp = (employment_type or "unknown").strip().lower()
    arr = (work_arrangement or "unknown").strip().lower()
    goal_emp = goals["employment_type"]
    prefs = goals["arrangement_preference"]

    reasons = []
    mismatch = False
    unknown = False

    if goal_emp == "either":
        pass
    elif emp == "unknown":
        unknown = True
        reasons.append("employment type not stated in the listing")
    elif emp != goal_emp:
        mismatch = True
        reasons.append(f"wants {goal_emp}, listing is {emp}")

    if arr == "unknown":
        unknown = True
        reasons.append("work arrangement not stated in the listing")
    elif arr in prefs:
        if prefs.index(arr) > 0:
            reasons.append(f"{arr} is acceptable but not your top choice ({prefs[0]})")
    else:
        mismatch = True
        reasons.append(f"prefers {'/'.join(prefs)}, listing is {arr}")

    if mismatch:
        fit = "mismatch"
    elif unknown:
        fit = "partial"
    else:
        fit = "match"

    if not reasons:
        reasons.append("employment type and work arrangement match your goals")

    return {
        "fit": fit,
        "reason": "; ".join(reasons),
        "listing_employment_type": emp,
        "listing_work_arrangement": arr,
    }


# --- Deterministic term extraction (no API calls) --------------------------
# Shared by tailor.py's keyword-coverage check and gap_report.py's gap-trend
# aggregation. Tokenizes tech-resume text so skill names survive as single
# terms ("C++", "C#", "Node.js", ".NET", "CI/CD"), and provides a stopword set
# covering common English plus job-listing/gap-note boilerplate, so what's
# left after filtering is skill/topic-shaped.

_TERM_RE = re.compile(r"[A-Za-z.#+][A-Za-z0-9.#+/-]*")

STOPWORDS = frozenset("""
a about above across after all also an and any are as at be because been
before being below between both but by can could did do does doing down
during each etc few for from further had has have having he her here hers him
his how i if in into is it its itself just like me more most my no nor not of
off on once only or other our ours out over own same she should so some such
than that the their theirs them then there these they this those through to
too under until up very was we were what when where which while who whom why
will with would you your yours
ability able additional advantage applicants application apply benefits bonus
candidate candidates career company compensation culture day days
demonstrated description desired duties employee employees employer
environment equal equivalent excellent experience experienced expertise
familiar familiarity following full fully great highly hire hiring ideal
including insurance job join knowledge level looking minimum month
months must new nice offer opportunities opportunity paid part pay per plus
position preferred prior proficiency proficient proven qualification
qualifications range related relevant required requirement requirements
responsibilities responsibility responsible role roles salary seeking similar
skill skills someone strong success successful team teams time title track
understanding week willing within work working world year years
clear clearly direct directly evidence explicit explicitly gap gaps lack
lacking lacks limited listed listing mention mentioned mentions missing none
note resume shown shows stated
assist build collaborate communicate contribute create define deliver
develop drive engage ensure execute help identify implement improve lead
maintain manage mentor optimize participate perform provide review support
write
""".split())


def term_token_spans(text: str) -> list[tuple[str, int]]:
    """(token, start_offset) for every word-ish token, in order, case preserved.

    Keeps skill punctuation intact ("C++", ".NET", "CI/CD", "Node.js") while
    stripping sentence punctuation off token ends. Stopwords are NOT removed
    here — callers filter against STOPWORDS so they can also see adjacency
    (bigrams) or the surrounding context (sentence position).
    """
    tokens = []
    for m in _TERM_RE.finditer(text):
        tok = m.group().rstrip(".-/")  # "Node.js." -> "Node.js"; "C++" untouched
        if len(tok) >= 2 and any(ch.isalpha() for ch in tok):
            tokens.append((tok, m.start()))
    return tokens


def term_tokens(text: str) -> list[str]:
    """The tokens of term_token_spans(), without offsets."""
    return [tok for tok, _ in term_token_spans(text)]


def get_client() -> anthropic.Anthropic:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not set.\n"
            "Get a key from https://console.anthropic.com/ and either:\n"
            "  - add it to a .env file in the project root: ANTHROPIC_API_KEY=sk-ant-...\n"
            "  - or export it: export ANTHROPIC_API_KEY=sk-ant-..."
        )
    return anthropic.Anthropic()


def _response_text(response) -> str:
    """Extract the text block, turning truncation/refusal into a clear error.

    A response cut off at max_tokens still bills for everything generated, so
    surface it as a RuntimeError (which every CLI already catches) instead of
    letting a half-finished JSON blob or profile slip through.
    """
    if response.stop_reason == "max_tokens":
        raise RuntimeError(
            "Claude's response was cut off by the max_tokens limit before finishing; "
            "the output is incomplete. Raise max_tokens for this call and retry."
        )
    text = next((block.text for block in response.content if block.type == "text"), None)
    if text is None:
        raise RuntimeError(
            f"Claude returned no text content (stop_reason: {response.stop_reason})."
        )
    return text


def call_claude_json(
    system_prompt: str, user_content: str, schema: dict, max_tokens: int = 4000, model: str = MODEL
) -> dict:
    client = get_client()
    response = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system_prompt,
        output_config={"format": {"type": "json_schema", "schema": schema}},
        messages=[{"role": "user", "content": user_content}],
    )
    return json.loads(_response_text(response))


def call_claude_text(system_prompt: str, user_content: str, max_tokens: int = 2000) -> str:
    client = get_client()
    response = client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=system_prompt,
        messages=[{"role": "user", "content": user_content}],
    )
    return _response_text(response)
