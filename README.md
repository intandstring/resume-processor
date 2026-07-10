# resume-processer

A pipeline that helps you tailor job applications, usable two ways: a set of
CLIs, and a local web UI (`app.py`) on top of the same code.

0. (Optional, one-time-ish) Synthesize a master resume profile from your raw
   documents (old resumes, LinkedIn export, project decks) — `master_resume/build_profile.py`
1. Ingest a job listing from a URL or file, distill it to markdown, and score
   how well your profile matches it — `add_job_listing.py` (and `rank_jobs.py`
   to triage several listings at once)
2. An ATS-friendly, tailored resume (PDF) — `tailor.py`
3. A tailored cover letter (PDF) — `cover_letter.py`
4. Draft answers to a job application's custom questions (text file) — `answer_questions.py`

Step 0 is rare — you build your master profile once (and re-run it only when
you have meaningfully new material). Steps 1–4 are what you run per job.

**Two ways to drive it:** use the **CLI** to build your profile (and to ingest
listings from a local file), and the **web UI** to run everything else from your
browser — paste a listing URL to add and score it, triage the ranked board,
track application status and notes, tweak your profile, and generate/download
the résumé, cover letter, and answers. Both share the same code and write the
same files, so you can mix and match freely. See
[CLI vs web UI](#cli-vs-web-ui) below.

Everything Claude writes is grounded in the profile's real resume — it
reorders, re-words, and re-emphasizes real material to match each job
listing. It never invents employers, skills, dates, or accomplishments.
Where a job listing wants something the resume doesn't clearly support, the
tools flag it instead of making it up.

**Every output is a draft.** Read it, fact-check it, and personalize it
before you submit anything.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Get an API key from the [Anthropic Console](https://console.anthropic.com/),
copy `.env.example` to `.env`, and put your key in it:

```bash
cp .env.example .env
# then edit .env and set ANTHROPIC_API_KEY=sk-ant-...
```

`.env` is gitignored, so your key stays local. Alternatively you can export
it in your shell instead: `export ANTHROPIC_API_KEY=sk-ant-...`

## Building your master profile from raw documents (optional)

If you don't already have a clean master resume written up, drop your raw
source material — old resume PDFs/Word docs, a LinkedIn export, project
write-ups, a portfolio slide deck (`.pdf`, `.docx`, `.pptx`, `.txt`, `.md`) —
into `master_resume/sources/`, then run:

```bash
python master_resume/build_profile.py --name alex
```

This extracts text from every supported file in `master_resume/sources/`,
sends it all to Claude with a strict no-fabrication instruction, and writes
the synthesized result to `profiles/alex.md` — ready to use with `tailor.py`,
`cover_letter.py`, and `answer_questions.py`. It only reorganizes and merges
what's actually in your source documents (e.g. combining two old resume
versions, filling in detail from a project deck); it never invents
experience. **Read the result before trusting it** — flag anything wrong and
fix it directly in the generated `.md` file.

You only need to do this once, and only need to re-run it if you have
significant new material to fold in (a new job, a new project write-up,
etc.) — otherwise just edit `profiles/<name>.md` by hand going forward.

## Profiles

Each person's master resume lives in `profiles/` as a single file
(`.md`, `.docx`, or `.txt`) named after them, e.g. `profiles/alex.md`,
`profiles/jamie.md`. This is the one place that holds real experience — put
everything true and complete in there (extra bullets, side projects,
metrics); the tools only select from and rephrase what's already in the
file, so more detail in the profile means better-tailored output.

See `profiles/example_profile.md` for the recommended structure (contact
info, summary, skills, experience, education). Copy it to
`profiles/<your_name>.md` and fill in your own information — anyone sharing
this repo can add their own profile the same way without touching anyone
else's file or the shared job listings/questions.

Every CLI takes `--profile <name>` (the filename without its extension) to
pick which profile to use.

## Usage

### Adding and scoring a job listing

```bash
python add_job_listing.py --profile alex https://example.com/careers/acme-swe
```

Point it at a job posting URL, or a local `.html`/`.txt`/`.md` file if the
site blocks scraping (save the page and pass that file instead). It fetches
and strips the page down to text, has Claude distill it into a clean
markdown listing at `job_listings/<slug>.md`, then scores how well
`--profile` matches it and writes:

- `resumes/<profile>/<slug>_match.md` — score, summary, matched strengths, gaps
- `resumes/<profile>/<slug>_match.json` — same data, machine-readable (used by `rank_jobs.py`)

The slug is derived from the URL or filename, not from anything Claude
writes. If `job_listings/<slug>.md` already exists, it's reused as-is (pass
`--force` to re-fetch and overwrite) — the score is always recomputed.

You can still skip this and just paste a job posting into a `.txt` file in
`job_listings/` by hand, as before; `add_job_listing.py` is a shortcut to get
it there plus a fit score.

#### Ranking scored listings

```bash
python rank_jobs.py --profile alex
```

Lists every listing scored so far for that profile, best match first — handy
once you've run `add_job_listing.py` against a handful of postings and want
to see which are worth pursuing.

#### Gap trends across listings

```bash
python gap_report.py --profile alex
```

Aggregates the gap notes from every scored listing and shows which missing
skills keep recurring ("Kubernetes: 5 of 8 listings") — i.e. the highest-ROI
thing to learn next, or real experience worth surfacing more clearly in your
profile. Pure read, no API calls. Also available in the web UI at
`/<profile>/gaps`.

### Tailored resume

```bash
python tailor.py --profile alex job_listings/acme_swe.txt
```

Writes `resumes/alex/acme_swe_resume.pdf` by default (override with `-o`).
Prints any gaps between the job listing and the profile's resume so you can
review them before applying, then runs deterministic checks on the finished
PDF (no extra API calls): the real page count, whether the fields an ATS must
parse (name, employers, titles) survive PDF text extraction, and which
keywords from the listing never made it into the resume — add one only if
your real experience supports it.

### Cover letter

```bash
python cover_letter.py --profile alex job_listings/acme_swe.txt --tone enthusiastic
```

`--tone` is one of `professional` (default), `enthusiastic`, `formal`, or
`conversational`. Writes `resumes/alex/acme_swe_cover_letter.pdf` by
default.

### Application question answers

```bash
python answer_questions.py --profile alex job_listings/acme_swe.txt questions/acme_questions.txt
```

The questions file has one question per line, `#` lines are comments, and
you can add an optional word limit with `[N words]` — see
`questions/example_questions.txt`. Writes
`resumes/alex/acme_questions_answers.txt` by default.

## Typical workflow per job

1. Run `add_job_listing.py --profile <you> <url-or-file>` (or save the
   listing to `job_listings/<company>_<role>.txt` by hand) and check the
   match score before investing more time.
2. If the application has custom questions, save them to
   `questions/<company>_<role>.txt`.
3. Run `tailor.py --profile <you>`, review the gap notes.
4. Run `cover_letter.py --profile <you>` with whatever tone fits the company.
5. Run `answer_questions.py --profile <you>` if there are custom questions.
6. Read everything in `resumes/<you>/`, fix anything Claude got wrong or
   generic, then submit.

Run `rank_jobs.py --profile <you>` any time you want to see all scored
listings ranked best-to-worst.

## Web UI

A local, single-user Flask app that wraps the same pipeline in a browser, so
you can triage listings, track applications, and generate documents without
retyping CLI commands.

```bash
source .venv/bin/activate
flask --app app run          # then open http://127.0.0.1:5000
```

It binds to `127.0.0.1` on purpose — it holds your resume data and triggers
API-key-backed calls, so keep it on your own machine and don't expose it.

What you can do in it:

- **Add a listing by URL** — paste a job posting URL into the box on the
  dashboard and hit **Add & score**; it fetches, distills, and scores the
  listing (same as `add_job_listing.py`), then drops you on its detail page.
  This spends API credits and takes ~10–40s. It accepts URLs only — for a saved
  `.html`/`.txt`/`.md` file, use the CLI. A "re-fetch" checkbox maps to the
  CLI's `--force`.
- **Ranked dashboard** (`/<profile>/jobs`) — every scored listing for a
  profile, best match first, colored by score. This reads the same
  `_match.json` files the scorer writes, whether you added the listing from the
  browser or the CLI.
- **Track each application** — set a status (Not started → Applied →
  Interviewing → Offer / Rejected), an applied date, and free-text notes per
  job. This is the one thing the web UI stores that the CLI doesn't: it lives
  in a local SQLite file (`app.db`, gitignored). Re-scoring a listing updates
  its score without wiping your status/notes.
- **Job detail page** (click *Open →*) — the distilled listing and match
  breakdown side by side, plus buttons to generate the résumé, cover letter
  (pick a tone), and question answers (paste the questions in). Generated
  files are listed with download links. Each generate button calls Claude and
  takes ~10–40s, during which the page pauses.
- **Edit your profile** (`/<profile>/profile`) — view and tweak a `.md`/`.txt`
  profile in the browser and save it back in place. (`.docx` profiles are
  read-only here — edit those in Word.)

The generate buttons run the exact same code as `tailor.py`,
`cover_letter.py`, and `answer_questions.py`, and write to the same
`resumes/<profile>/` paths — so a résumé you generate in the browser is
identical to one from the CLI, and vice versa.

The web UI can now add a listing from a **URL** (the box on the dashboard).
Adding one from a saved **local file** (`.html`/`.txt`/`.md`) is still a CLI
step (`add_job_listing.py`); either way, once scored it shows up on the
dashboard.

## CLI vs web UI

Both hit the same files, so use whichever fits the moment. Rough division of
labor:

| Task | Use | Why |
| --- | --- | --- |
| Build/rebuild your master profile from raw docs | **CLI** — `build_profile.py` | No web screen for this; it's a rare one-off. |
| Small edits to an existing profile | **Either** | Web textarea for quick tweaks; your editor for big rewrites. |
| Ingest + score a new job listing from a **URL** | **Either** | Paste the URL on the dashboard, or run `add_job_listing.py`. |
| Ingest + score a listing from a **local file** | **CLI** — `add_job_listing.py` | Web intake takes URLs only; files go through the CLI. |
| See listings ranked by fit | **Either** | `rank_jobs.py` for a quick terminal list; the dashboard for a richer view. |
| Track application status + notes | **Web UI** | The CLI has no notion of status/notes — this is web-only state. |
| Generate résumé / cover letter / answers | **Either** | Same code both ways; browser is handier when juggling several docs. |
| Scripting / automation / running headless | **CLI** | Composable, no browser needed. |

A common rhythm: live in the browser — paste listing URLs to add and score
them, triage the board, generate documents, and keep notes on where each
application stands — and drop to the terminal for local-file listings, bulk
scripting, or rebuilding your profile.

## Project layout

```
master_resume/          builds profiles/<name>.md from raw source documents (step 0)
  build_profile.py
  extract.py
  sources/               your raw resumes/decks/exports go here (gitignored contents)
profiles/       one master resume per person (gitignored contents — personal data)
job_listings/   distilled/pasted-in job descriptions, shared across profiles
questions/      custom application question files, shared across profiles
resumes/        generated output, namespaced per profile (gitignored contents)
                  includes <slug>_match.md / .json from add_job_listing.py
add_job_listing.py   fetches/distills a job listing and scores it against a profile
rank_jobs.py          lists a profile's scored listings, best match first
gap_report.py         gap themes recurring across scored listings (no API calls)
tailor.py             tailored résumé PDF
cover_letter.py       tailored cover letter PDF
answer_questions.py   drafts answers to custom application questions
app.py                local Flask web UI over the whole pipeline
tracker.py            SQLite layer for the web UI's application status + notes
templates/            Jinja templates for the web UI
app.db                web UI's tracking database (gitignored, auto-created)
```

## Out of scope

`add_job_listing.py` fetches one job posting URL at a time that you give it —
it does not crawl or search job boards, and nothing here auto-submits
applications. The web UI is a local, single-user tool, not a hosted service.
You still supply each listing and review every output yourself.
