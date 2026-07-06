# resume-processer

A small CLI pipeline that helps you tailor job applications:

0. (Optional, one-time-ish) Synthesize a master resume profile from your raw
   documents (old resumes, LinkedIn export, project decks) — `master_resume/build_profile.py`
1. An ATS-friendly, tailored resume (PDF) — `tailor.py`
2. A tailored cover letter (PDF) — `cover_letter.py`
3. Draft answers to a job application's custom questions (text file) — `answer_questions.py`

Step 0 is rare — you build your master profile once (and re-run it only when
you have meaningfully new material). Steps 1–3 are what you run per job.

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

Save each job listing you're applying to as a `.txt` file in
`job_listings/`.

### Tailored resume

```bash
python tailor.py --profile alex job_listings/acme_swe.txt
```

Writes `resumes/alex/acme_swe_resume.pdf` by default (override with `-o`).
Prints any gaps between the job listing and the profile's resume so you can
review them before applying.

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

1. Save the job listing text to `job_listings/<company>_<role>.txt`.
2. If the application has custom questions, save them to
   `questions/<company>_<role>.txt`.
3. Run `tailor.py --profile <you>`, review the gap notes.
4. Run `cover_letter.py --profile <you>` with whatever tone fits the company.
5. Run `answer_questions.py --profile <you>` if there are custom questions.
6. Read everything in `resumes/<you>/`, fix anything Claude got wrong or
   generic, then submit.

## Project layout

```
master_resume/          builds profiles/<name>.md from raw source documents (step 0)
  build_profile.py
  extract.py
  sources/               your raw resumes/decks/exports go here (gitignored contents)
profiles/       one master resume per person (gitignored contents — personal data)
job_listings/   pasted-in job descriptions, shared across profiles
questions/      custom application question files, shared across profiles
resumes/        generated output, namespaced per profile (gitignored contents)
```

## Out of scope

This tool does not scrape job boards, provide a web UI, or auto-submit
applications — you paste in listings and review outputs yourself.
