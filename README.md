# resume-processer

A small CLI toolkit that helps you tailor job applications. Given your master
resume and a job listing, it generates:

1. An ATS-friendly, tailored resume (PDF) — `tailor.py`
2. A tailored cover letter (PDF) — `cover_letter.py`
3. Draft answers to a job application's custom questions (text file) — `answer_questions.py`

Everything Claude writes is grounded in your real resume — it reorders,
re-words, and re-emphasizes real material to match each job listing. It never
invents employers, skills, dates, or accomplishments. Where a job listing
wants something your resume doesn't clearly support, the tools flag it
instead of making it up.

**Every output is a draft.** Read it, fact-check it, and personalize it
before you submit anything.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Get an API key from the [Anthropic Console](https://console.anthropic.com/)
and export it:

```bash
export ANTHROPIC_API_KEY=sk-ant-...
```

## Usage

Put your resume in `resumes/` (`.docx`, `.txt`, or `.md`), and save each job
listing you're applying to as a `.txt` file in `job_listings/`.

### Tailored resume

```bash
python tailor.py resumes/my_resume.docx job_listings/acme_swe.txt
```

Writes `output/acme_swe_resume.pdf` by default (override with `-o`). Prints
any gaps between the job listing and your resume so you can review them
before applying.

### Cover letter

```bash
python cover_letter.py resumes/my_resume.docx job_listings/acme_swe.txt --tone enthusiastic
```

`--tone` is one of `professional` (default), `enthusiastic`, `formal`, or
`conversational`. Writes `output/acme_swe_cover_letter.pdf` by default.

### Application question answers

```bash
python answer_questions.py resumes/my_resume.docx job_listings/acme_swe.txt questions/acme_questions.txt
```

The questions file has one question per line, `#` lines are comments, and
you can add an optional word limit with `[N words]` — see
`questions/example_questions.txt`. Writes `output/acme_questions_answers.txt`
by default.

## Typical workflow per job

1. Save the job listing text to `job_listings/<company>_<role>.txt`.
2. If the application has custom questions, save them to
   `questions/<company>_<role>.txt`.
3. Run `tailor.py`, review the gap notes, and edit the PDF's source data if
   needed.
4. Run `cover_letter.py` with whatever tone fits the company.
5. Run `answer_questions.py` if there are custom questions.
6. Read everything, fix anything Claude got wrong or generic, then submit.

## Out of scope

This tool does not scrape job boards, provide a web UI, or auto-submit
applications — you paste in listings and review outputs yourself.
