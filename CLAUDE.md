# resume-processer — CLAUDE.md

## What this is

Resume Tailor Pipeline: three Python CLIs that use the Claude API to tailor
a candidate's real resume to a specific job listing.

- `tailor.py` — tailored ATS-friendly resume PDF
- `cover_letter.py` — tailored cover letter PDF
- `answer_questions.py` — draft answers to custom application questions

**Hard rule, enforced in every system prompt:** never fabricate employers,
titles, dates, skills, or accomplishments. Only reorder/re-word/re-emphasize
what's actually in the candidate's resume. Where the job listing wants
something the resume doesn't support, flag it (`gap_notes` / `note` fields)
instead of inventing it.

**Out of scope, don't add:** job-board scraping, a web UI, auto-submission.

## Architecture

- `common.py` — shared helpers used by all three CLIs:
  - `resolve_profile(name)` — looks up `profiles/<name>.{md,docx,txt}`
  - `load_resume_text(path)` — reads `.md`/`.txt` directly, `.docx` via `python-docx`
  - `get_client()` — builds an `anthropic.Anthropic()` client; raises `RuntimeError`
    with a clean message if `ANTHROPIC_API_KEY` isn't set
  - `call_claude_json(system_prompt, user_content, schema, max_tokens)` — uses
    `output_config: {"format": {"type": "json_schema", "schema": ...}}` for
    guaranteed structured output (not manual markdown-fence stripping)
  - `call_claude_text(...)` — plain text completion (used for cover letters)
- Model: `claude-opus-4-8` (`common.MODEL`). Don't downgrade without being
  asked explicitly.
- `ANTHROPIC_API_KEY` comes from the environment or a local `.env` file
  (loaded via `python-dotenv`'s `load_dotenv()` at the top of `common.py`).
  Never hardcode a key or read it from anywhere else.
- PDFs are rendered with `reportlab` (`SimpleDocTemplate` + `Paragraph`),
  single-column, no tables — keeps them ATS-parseable.

## Multi-profile design

Multiple people can share this repo without touching each other's files:

- `profiles/<name>.{md,docx,txt}` — one master resume per person. This is
  the only place real experience lives; put everything true and complete
  in there. Contents are gitignored except `example_profile.md`.
- Every CLI takes `--profile <name>` (required) to select which profile to use.
- `resumes/<profile>/...` — generated output, namespaced per profile so
  outputs never collide. Contents are gitignored.
- `job_listings/` and `questions/` are shared across profiles (a job listing
  is the same regardless of who's applying).

Default output paths (overridable with `-o`):
- `resumes/<profile>/<job_listing_stem>_resume.pdf`
- `resumes/<profile>/<job_listing_stem>_cover_letter.pdf`
- `resumes/<profile>/<questions_stem>_answers.txt`

## Conventions to preserve

- Every Claude-calling code path in each CLI's `main()` wraps the call in
  `try/except RuntimeError` and exits cleanly (`sys.exit(1)`) instead of
  letting a missing-API-key error produce a raw traceback. File-loading
  errors are similarly caught (`FileNotFoundError`, `ValueError`).
- Don't make live Anthropic API calls in this repo (smoke tests, etc.)
  without the user's explicit go-ahead — it spends their API credits.
- Keep schemas' `additionalProperties: False` on every JSON schema object
  passed to `call_claude_json`, to keep Claude's structured output tight.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then set ANTHROPIC_API_KEY=sk-ant-...
```

## Project layout

```
common.py             shared helpers (Claude calls, profile/file loading)
tailor.py             tailored resume PDF CLI
cover_letter.py        tailored cover letter PDF CLI
answer_questions.py    draft Q&A answers CLI
profiles/              one master resume per person (gitignored contents)
job_listings/           pasted-in job descriptions, shared across profiles
questions/              custom application question files, shared across profiles
resumes/                generated output, namespaced per profile (gitignored contents)
```
