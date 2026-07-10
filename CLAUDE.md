# resume-processer — CLAUDE.md

## What this is

Resume Tailor Pipeline: seven Python CLIs that use the Claude API to go from
raw source documents to a job-tailored application.

- `master_resume/build_profile.py` — synthesizes `profiles/<name>.md` from
  raw source docs (old resumes, LinkedIn export, project decks). Run rarely
  (once, or when there's meaningfully new material). This is the one-time
  (ish) step that produces the `profiles/<name>.md` all the others consume.
- `add_job_listing.py` — ingests a job listing from a URL or local file,
  distills it into `job_listings/<slug>.md`, and scores the profile's fit
  against it (writes `resumes/<profile>/<slug>/match.{md,json}`).
- `rank_jobs.py` — lists the scored listings for a profile, best match first
  (reads the `match.json` files `add_job_listing.py` wrote; no API calls).
- `gap_report.py` — aggregates the `gaps` across a profile's scored listings
  and reports the recurring gap terms (no API calls).
- `tailor.py` — tailored ATS-friendly resume PDF.
- `cover_letter.py` — tailored cover letter PDF.
- `answer_questions.py` — draft answers to custom application questions.

`add_job_listing`, `tailor`, `cover_letter`, and `answer_questions` are run
per job listing; `rank_jobs` and `gap_report` are read-only overviews across
listings.

**Hard rule, enforced in every system prompt:** never fabricate employers,
titles, dates, skills, or accomplishments. Only reorder/re-word/re-emphasize
what's actually in the candidate's resume (or, for `build_profile.py`, what's
actually in the source documents; for `add_job_listing.py`'s distill step,
what's actually in the fetched posting). Where the job listing wants something
the resume doesn't support, flag it (`gap_notes` / `gaps` / `note` fields)
instead of inventing it.

**Out of scope, don't add:** multi-listing job-board crawling,
auto-submission. (Fetching a *single* listing by URL is in scope — that's what
`add_job_listing.py` does — but crawling a board's search results is not.)

A local **web UI** (`app.py`, Flask) is now in scope — see the "Web UI" section
below. It's a thin layer over the same pipeline functions; it must not
duplicate pipeline logic or bypass the no-fabrication rules.

## Architecture

- `common.py` — shared helpers used by all the CLIs:
  - `resolve_profile(name)` — looks up `profiles/<name>.{md,docx,txt}`
  - `load_resume_text(path)` — reads `.md`/`.txt` directly, `.docx` via `python-docx`
  - `get_client()` — builds an `anthropic.Anthropic()` client; raises `RuntimeError`
    with a clean message if `ANTHROPIC_API_KEY` isn't set
  - `call_claude_json(system_prompt, user_content, schema, max_tokens)` — uses
    `output_config: {"format": {"type": "json_schema", "schema": ...}}` for
    guaranteed structured output (not manual markdown-fence stripping)
  - `call_claude_text(...)` — plain text completion (used for cover letters
    and `build_profile.py`)
  - `register_fonts()` / `pdf_text(text)` — PDF font setup + CJK-safe markup
    (see the fonts note below)
- Model: `claude-opus-4-8` (`common.MODEL`) for every judgment-heavy call
  (scoring, tailoring, cover letters, answers, profile building). Don't
  downgrade without being asked explicitly. One deliberate exception (user
  approved 2026-07): `add_job_listing.py`'s distill step passes
  `model=common.DISTILL_MODEL` (`claude-haiku-4-5`) — cleaning scraped HTML
  into markdown is mechanical extraction, and Haiku does it at ~1/5 the
  price. Keep new calls on `MODEL` unless they're similarly mechanical and
  the user signs off.
- `ANTHROPIC_API_KEY` comes from the environment or a local `.env` file
  (loaded via `python-dotenv`'s `load_dotenv()` at the top of `common.py`).
  Never hardcode a key or read it from anywhere else.
- PDFs are rendered with `reportlab` (`SimpleDocTemplate` + `Paragraph`),
  single-column, no tables — keeps them ATS-parseable.
- **Fonts / CJK support.** ReportLab's built-in fonts have no CJK glyphs, so
  PDFs use the bundled Unicode TrueType fonts in `fonts/` (Noto Sans + Noto
  Sans TC — Traditional Chinese; the resume/cover-letter prompts also ask Claude
  to write Chinese in Traditional characters), registered via
  `common.register_fonts()` (idempotent; call before
  building any PDF). Route every model-produced string through
  `common.pdf_text()` before placing it in paragraph markup — it XML-escapes
  the text (so `&`/`<`/`>` don't corrupt the markup) and wraps CJK runs in the
  CJK font so Chinese/Japanese/Korean actually render. Build intentional
  `<b>`/`<br/>` markup *around* the `pdf_text()` result, not through it. Don't
  swap in the official Noto Sans CJK `.otf`/`.ttc` — ReportLab can't embed CFF
  outlines; the bundled SC file is a TrueType static instance (see
  `fonts/README.md`).

## add_job_listing.py / rank_jobs.py / gap_report.py (listing-intake + ranking stage)

- `add_job_listing.py` — takes a job listing `source` (a `http(s)://` URL or a
  local `.html`/`.txt`/`.md` file) plus `--profile`, and:
  1. Loads the source. URLs are fetched with `requests` (15s timeout, 3MB cap,
     HTML content-type required) and stripped to text with BeautifulSoup
     (`html_to_text`, capped at 15k chars); `.html` files go through the same
     stripper; other files use `common.load_resume_text`.
  2. Distills the raw text into structured markdown via `call_claude_json`
     (`DISTILL_SCHEMA`: `title`, `company`, `markdown`, `employment_type`,
     `work_arrangement`) and writes it to `job_listings/<slug>.md` — employment
     type / arrangement go in as `**Employment type:**` / `**Work arrangement:**`
     labeled lines, recovered on reuse by `metadata_from_markdown` (defaulting
     to `unknown` for listing files distilled before this existed). `slug` comes
     from the URL path segment / netloc or the local filename (`slug_for_source`).
  3. Scores profile-vs-listing fit via a second `call_claude_json`
     (`MATCH_SCHEMA`: `score` 0–100, `summary`, `matched_strengths`, `gaps`)
     and writes `resumes/<profile>/<slug>/match.md` (human-readable) and
     `match.json` (machine-readable, consumed by `rank_jobs.py` and
     `gap_report.py`; since 2026-07 it carries the full match detail —
     `summary`, `matched_strengths`, `gaps` — older files lack those keys and
     `gap_report.py` falls back to parsing `match.md`). If the profile
     has a goals file, it also computes a deterministic **goal fit**
     (`common.compute_goal_fit`, no API call) from the listing's employment type
     / arrangement and stores it under a `goal_fit` key in `match.json` / a
     "Goal Fit" section in `match.md`. Goal fit is a *separate axis* from the
     0–100 score — it never changes the score or the ranking, only annotates.
  - Re-running reuses the existing `job_listings/<slug>.md` (skips the fetch +
    distill call) unless `--force` is passed; it always re-scores.
- `rank_jobs.py` — globs `resumes/<profile>/*/match.json`, sorts by `score`
  descending, and prints a ranked list. Makes **no** Claude/network calls.
- `gap_report.py` — reads the same `match.json` files and aggregates their
  `gaps` deterministically (`common.term_tokens` + `common.STOPWORDS`, **no**
  Claude/network calls): terms/bigrams appearing in ≥2 listings' gaps are
  "trends" — the recurring reasons this profile scores low, i.e. what to learn
  next or surface better in the profile. Core is `load_gap_trends(profile)`,
  shared with the web UI's `/<profile>/gaps` page.
- These three live at the repo root (not under `master_resume/`) and `import
  common` directly, since the root is already on `sys.path` when run from there.

## tailor.py (resume-generation notes)

- `RESUME_SCHEMA` includes `projects` and `certifications` arrays (filled only
  from real resume material — empty arrays otherwise, enforced in the system
  prompt) and an `education_first` boolean the model sets only for recent
  grads. Render order is Summary → Experience → Projects → Skills →
  Certifications → Education; `education_first` moves Education up under the
  summary — experienced candidates must lead with experience.
- After rendering, `generate_resume` runs deterministic **post-generation
  checks** (`run_resume_checks`, no API calls) and returns them as a third
  tuple element `(output_path, gap_notes, checks)`: real page count (warns
  above 2), a pypdf round-trip verifying ATS-critical fields (name, employers,
  titles, degrees) survive text extraction, and `keyword_coverage` — listing
  terms (tech-shaped tokens, mid-sentence proper nouns, or words repeated 3+
  times, via `common.term_token_spans`) missing from the tailored resume.
  These are review warnings for the human, never auto-edits — adding a missing
  keyword is only legitimate when the candidate's real experience supports it.
  The CLI prints them; the web route flashes them.

## master_resume/ (profile-building stage)

- `master_resume/extract.py` — dispatches text extraction by extension:
  `.pdf` via `pypdf`, `.docx` via `common.extract_text_from_docx`, `.pptx`
  via `python-pptx` (slide shape text + speaker notes), `.txt`/`.md` read
  directly.
- `master_resume/build_profile.py` — globs `master_resume/sources/` (or
  `--sources-dir`), extracts text from every supported file, and sends it
  all to Claude in one call (`common.call_claude_text`) with a system prompt
  that: forbids fabrication, instructs merging of overlapping/duplicate
  source material (e.g. two old resume versions) while flagging genuine
  conflicts instead of guessing, and requires exhaustive output (this file
  feeds `tailor.py` etc., which do the trimming later — the profile itself
  should stay maximally complete). Output structure mirrors
  `profiles/example_profile.md`, which is read at runtime and embedded in
  the system prompt as the formatting example.
- Both files insert the repo root onto `sys.path` at import time (they live
  in a subdirectory but need `import common` to work regardless of the
  invocation cwd) — preserve this pattern rather than turning the repo into
  an installed package.
- `master_resume/sources/` — gitignored except `.gitkeep`; holds the raw
  documents you're synthesizing from. Not namespaced per profile (it's your
  own local raw material for whichever profile you're currently building).
- v1 is one-shot only: every run regenerates the profile from scratch. There
  is intentionally no `--merge`/`--existing` flag to fold new docs into an
  already-built profile — if that's needed later, ask before adding it
  rather than assuming the shape it should take.

## Multi-profile design

Multiple people can share this repo without touching each other's files:

- `profiles/<name>.{md,docx,txt}` — one master resume per person. This is
  the only place real experience lives; put everything true and complete
  in there. Contents are gitignored except `example_profile.md`.
- `profiles/<name>.goals.json` — optional per-profile **job-type goals**
  (what *kind* of job this profile is after, distinct from qualification fit):
  `employment_type` (one of `common.EMPLOYMENT_TYPES`),
  `arrangement_preference` (ordered subset of `common.WORK_ARRANGEMENTS`;
  first = most preferred, anything not listed is off-goal), and free-text
  `notes`. Loaded/validated via `common.load_goals`, written via
  `common.save_goals` (the single shared validator — don't hand-write the
  file elsewhere). Absent → goal fit is skipped entirely (fully backward
  compatible). Contents gitignored except `example_profile.goals.json`
  (a format reference); real goals are created/edited via the web UI's
  `/<profile>/goals` editor.
- Every CLI takes `--profile <name>` (required) to select which profile to use.
- `resumes/<profile>/...` — generated output, namespaced per profile so
  outputs never collide. Contents are gitignored.
- `job_listings/` and `questions/` are shared across profiles (a job listing
  is the same regardless of who's applying).

All generated output for one job listing lives in a per-listing folder,
`resumes/<profile>/<slug>/` (where `<slug>` is the job-listing-file stem),
built via `common.resume_dir(profile, slug)`. Route every output path through
that helper rather than reconstructing `Path("resumes") / profile / ...`.

Default output paths (`-o` overrides the PDF/txt outputs; `add_job_listing.py`
paths are derived from the slug and not overridable):
- `resumes/<profile>/<job_listing_stem>/resume.pdf`
- `resumes/<profile>/<job_listing_stem>/cover_letter.pdf`
- `resumes/<profile>/<job_listing_stem>/<questions_stem>_answers.txt`
  (the web UI writes plain `answers.txt`)
- `resumes/<profile>/<slug>/match.md` and `match.json`
- `job_listings/<slug>.md` — distilled listing (shared across profiles)

## Web UI (app.py — local Flask layer)

A single-user, localhost-only Flask app that wraps the existing pipeline. Run
with `flask --app app run` (or `python app.py`) and open http://127.0.0.1:5000.
Bound to localhost by design — it holds resume data and triggers API-key-backed
calls, so don't expose it.

- **Reuses pipeline functions, never reimplements them.** The web routes call
  the same importable functions the CLIs do (e.g. `rank_jobs.load_ranked`).
  When adding a route that generates something, extract the CLI's core into a
  callable function and have both the CLI `main()` and the route call it —
  don't copy logic into `app.py`.
- **`tracker.py` — the one piece of genuinely new state.** The pipeline's
  artifacts (distilled listings, `match.json`, PDFs) stay on disk exactly as
  the CLIs write them. `tracker.py` adds a SQLite DB (`app.db`, gitignored)
  holding only per-`(profile, slug)` application `status` + free-text `notes`,
  seeded from the match JSON via `upsert_from_match` (which syncs
  title/company/score but never clobbers the user's status/notes). Statuses
  are the fixed `tracker.STATUSES` list.
- **Routes.** Read/track (no API calls): `/` profile list, `/<profile>/jobs`
  ranked dashboard (rows show a goal-fit badge when the profile has goals),
  `/<profile>/gaps` gap-trend report (renders `gap_report.load_gap_trends`),
  `/<profile>/jobs/<slug>/track` status+notes, `/<profile>/profile` view/edit,
  `/<profile>/goals` — the structured form that creates/edits
  `profiles/<profile>.goals.json` (reads `common.load_goals`, writes
  `common.save_goals`; no API calls). Generation (each spends API credits):
  `/<profile>/jobs/<slug>` detail page, `/<profile>/jobs/<slug>/generate/{resume,
  cover-letter,answers}` (POST), and `/<profile>/files/<name>` download
  (served via `send_from_directory` from `resumes/<profile>/`, which blocks
  path traversal).
- **Generation reuses the CLI cores.** Each generate route calls the same
  function the CLI's `main()` does — `tailor.generate_resume`,
  `cover_letter.generate_cover_letter`, `answer_questions.generate_answers`
  (fed by `parse_questions_text`). Those functions raise
  `FileNotFoundError`/`ValueError`/`RuntimeError`; both the CLI and the routes
  catch that trio (routes surface it as a `flash` message). Don't reimplement
  generation in `app.py`.
- **Generation is synchronous** — a POST blocks ~10–40s on the Claude call.
  Fine for a single local user; if it becomes annoying, add a background-job
  queue rather than making the routes fatter.
- Templates live in `templates/` (Jinja, server-rendered, no build step).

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
master_resume/         profile-building stage (step 0)
  build_profile.py       synthesizes profiles/<name>.md from source docs
  extract.py              pdf/docx/pptx/txt/md text extraction
  sources/                raw source documents (gitignored contents)
add_job_listing.py    fetch/distill a listing (URL or file) + score profile fit
rank_jobs.py           list scored listings for a profile, best match first
gap_report.py          gap themes recurring across scored listings (no API calls)
tailor.py             tailored resume PDF CLI
cover_letter.py        tailored cover letter PDF CLI
answer_questions.py    draft Q&A answers CLI
profiles/              one master resume per person (gitignored contents);
                       optional <name>.goals.json sidecar holds job-type goals
job_listings/           distilled/pasted-in job descriptions, shared across profiles
questions/              custom application question files, shared across profiles
resumes/                generated output, namespaced per profile (gitignored contents)
```

Key dependencies (`requirements.txt`): `anthropic`, `python-docx`, `reportlab`,
`python-dotenv`, `pypdf`, `python-pptx`, and — for `add_job_listing.py`'s URL
fetch — `requests` and `beautifulsoup4`.
