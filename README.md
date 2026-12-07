# n8n Job Discovery & Application Assistant

Self-hosted [n8n](https://n8n.io) workflows that turn job-alert e-mails (LinkedIn, Indeed, XING, Stepstone)
into a scored job tracker in Google Sheets, send a daily HTML report, enrich vacancies from their public job
pages and prepare tailored cover letters for review. **Nothing is ever sent to an employer without an explicit
manual approval step.**

Author: **Winston W.** · [LinkedIn](https://www.linkedin.com/in/winston-it)

> **Status: personal project, single user.** I built it for my own Werkstudent job search in Berlin. Each
> workflow was tested with manual runs on my own data (real alert e-mails, my own Sheet, e-mails to myself).
> In December 2026 I activated three of them
> (discovery, job details, letter preparation) on a daily schedule in my self-hosted n8n. The e-mail submission
> workflow is built and was tested only with e-mails to my own address. It stays **inactive**: I submit
> applications myself. This is not a hosted product and it has no multi-user support.
>
> While preparing this repository I fixed a URL-association edge case in `restore_source_metadata.js` and added
> regression tests (see *Known limitations*). That fix is in this repository but not yet in my own running instance.

## What it does

| Workflow | Trigger | What happens |
|---|---|---|
| **Job Alert v2** | daily 08:00 | Reads alert e-mails from Gmail. A deterministic Code node strips every link and replaces vacancy links with reference markers. DeepSeek then extracts the vacancies and scores them against a candidate profile. Job URLs are restored **only** from verified public job IDs, never from LLM output. Rows are upserted into Google Sheets, and an HTML report lists the new vacancies. |
| **Job Details Enrichment** | daily 08:30 | For rows with a verified public URL it fetches the public job page (1 request / 20 s, no login, no cookies). DeepSeek extracts tasks, requirements, hours and requested documents. The workflow records whether the ad still looks open. It also matches application-confirmation e-mails to rows (deterministic, read-only). |
| **Job Application Preparation** | daily 09:00 | Picks open, non-duplicate rows. DeepSeek chooses a CV variant (A/B/C) and writes a cover letter from a fact-only profile. Contact data is inserted locally, and the letter is checked for invented facts and generic phrasing. The result gets the status `awaiting_approval` or `needs_review`. |
| **Job Application Submission** | manual, **inactive** | `approved` → preview e-mail to yourself → `send_approved` (set by you) → fingerprint check → send via Gmail. Unclear results are never resent automatically. |

Helper tools (Python, standard library only) build the workflow files, deploy them through the local n8n API,
create portal-application folders (cover-letter PDF, CV copy, form answers) and sanitize execution data.

## How it works

```
Gmail job alerts ──► Clean & Extract (JS) ──► DeepSeek: extract + score ──► Restore Source Metadata (JS)
   (allow-listed       links → [JOB_REF_001]     (sees no URLs, no tracking     ref validated against the
    senders only)      canonical IDs kept aside   tokens, treats mail as data)   e-mail's own reference map
                                                                                         │
                     Daily HTML report ◄── Upsert Google Sheet ◄── Deduplicate (URL / job ID / title+company+city)
                                                  │
              ┌───────────────────────────────────┴───────────────────────────────┐
              ▼                                                                   ▼
   Job Details Enrichment                                        Job Application Preparation
   public job page → DeepSeek extraction                         profile + ad → DeepSeek letter → local checks
   → job_details / availability / confirmations                  → status awaiting_approval | needs_review
                                                                              │ (you review in the Sheet)
                                                                              ▼
                                                   Job Application Submission (inactive by default)
                                                   preview to own address → explicit send approval → Gmail
```

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Tech stack

- **n8n** (self-hosted in Docker): Gmail, Google Sheets, HTTP Request, Code (JavaScript) and LangChain nodes
- **DeepSeek** chat model with structured output (JSON schema) via the n8n LangChain nodes
- **JavaScript** for all Code-node logic in `src/nodes/`, tested with Node's built-in test runner
- **Python 3** (standard library only) for build, deploy, sanitizing and PDF tools in `tools/`
- **Google Sheets** as the tracker and review interface, **Gmail** for input, reports and the optional sending step

## Repository layout

```
src/nodes/          Code-node source (single source of truth for the JavaScript in the workflows)
tools/              build_*.py (generate workflow/*.json), n8n_read/n8n_import (local n8n API),
                    sanitize/make_fixtures (privacy), make_portal_package / daily_packages (PDF + form answers)
workflow/           importable n8n workflows (generated; placeholders instead of IDs and credentials)
tests/parsers/      Node tests: URL association, deduplication, letter checks, submission state machine
tests/security/     Python tests: sanitizer, fixture leak scan, API read tool, portal packages
tests/fixtures/     INVENTED sample alert e-mails (tools/make_sample_fixtures.py)
examples/           invented example of the private Application_Documents folder
docs/               architecture notes
```

## How to run it

**Requirements:** Docker, n8n 2.x (all workflow files import into n8n 2.44.4), Node.js 22+ and Python 3.11+ (only
for the tests and tools; standard library only, no `npm`/`pip` install needed), a Google account (Gmail + Sheets)
and a DeepSeek API key (paid usage, see token figures below).

1. **Start n8n** (bound to localhost only):
   ```bash
   docker run -d --name n8n -p 127.0.0.1:5678:5678 -v n8n_data:/home/node/.n8n -e GENERIC_TIMEZONE=Europe/Berlin docker.n8n.io/n8nio/n8n
   ```
2. **Create credentials in n8n:** Gmail OAuth2 (read), Gmail OAuth2 (send), Google Sheets OAuth2 and DeepSeek.
   A self-hosted n8n needs your own Google Cloud OAuth client (Gmail API and Google Sheets API enabled, n8n's
   OAuth redirect URL added). The n8n documentation on Google credentials describes the steps.
3. **Create a Google Sheet** with a tab `Jobs` and this header row:
   `job_key, title, company, location, platform, employment_type, weekly_hours, remote_status, salary, category,
   relevance_score, recommendation, reason, description, requires_verification, job_url, gmail_url, email_id,
   email_date, application_status, cv_version, cover_letter, application_date, follow_up_date, notes`.
   The enrichment workflow adds `job_check, job_checked_at, job_details, job_availability, application_email,
   application_email_source` automatically.
4. **Import** `workflow/Job Alert v2.json` (n8n → *Workflows → Import from file*). In every Gmail, Sheets and
   DeepSeek node, select your credential (the files contain `YOUR_..._CREDENTIAL_ID` placeholders). Select your
   sheet instead of `YOUR_SHEET_ID`, and set the report recipient in *Send a message* (`you@example.com`).
5. **Adapt the candidate profile.** The *Basic LLM Chain* prompt contains an **example** profile, plus job
   priorities, location and scoring rules. Edit it in the node, or in `workflow/Job Alert.json` and regenerate with
   `python -I tools/build_workflow_v2.py`.
6. Optional: **job details and letter preparation**
   ```bash
   cp -r examples/application_documents ../Application_Documents   # then replace with your own data
   python -I tools/build_details_workflow.py
   python -I tools/build_application_prep.py      # deployable files go to ../Application_Documents/n8n_build/
   ```
   Import `workflow/Job Details Enrichment.json` and `../Application_Documents/n8n_build/Job Application
   Preparation.json`, and select your credentials as in step 4. The files in `n8n_build/` contain your profile
   and contact data, so they stay outside the repository.
7. Run each workflow manually once and check the Sheet before you activate a schedule.
8. Optional: deploy and inspect through the local n8n REST API (`tools/n8n_import.py`, `tools/n8n_read.py`).
   Create an API key in n8n (*Settings → n8n API*) and set the variables from `.env.example` in your shell.

**Tests** (no n8n, no network needed):
```bash
node --test "tests/parsers/**/*.test.js"            # 45 tests
python -I -m unittest discover -s tests/security     # 26 tests
```

## Security and privacy notes

- **E-mails and job ads are untrusted input.** Prompts tell the model to treat them as data. Its output is
  validated against JSON schemas, and URLs, e-mail addresses and phone numbers are stripped from generated letters.
- **No tracking links reach the LLM, the Sheet or the report.** Only canonical URLs built from verified public
  job IDs (LinkedIn `/jobs/view/<id>/`, Indeed `viewjob?jk=<id>`) are stored. Everything else falls back to the Gmail link.
- **Personal data stays outside the repository.** The CV, contact data and references are read from `APP_DOCS`
  at build time and injected only into deployable files outside the project. The LLM receives the professional
  profile only (the build refuses if it contains contact data).
- **No automatic submission.** Sending needs two separate manual status changes (`approved`, then
  `send_approved`) and a matching content fingerprint. A run with an unclear result ends in `check_sent`, never in a resend.
- **Local tooling only:** the API tools accept only `localhost` n8n URLs, read the API key from the environment,
  never print it, and refuse to save raw execution data inside the project or a OneDrive folder.
- **Public job pages only:** no login, no cookies, rate-limited. Bot checks and HTTP 401/403/429 responses are
  recorded as `access_restricted` or `rate_limited`; the workflow never tries to get around them.
- The workflow files in this repository contain placeholders instead of credential IDs, the Sheet ID and e-mail
  addresses. The test fixtures are invented.

## Known limitations

- The schedules are chained by time (08:00 / 08:30 / 09:00), not by completion. n8n runs only while the host is on.
- A vacancy that appears again overwrites its score and reason fields. The filter drops fully remote vacancies
  (`remote_status` "Remote") and vacancies without a location. There is no report on days without alert e-mails,
  and no error workflow yet.
- Indeed job pages answer automated requests with a bot check, so they are marked `access_restricted`.
- Gmail drafts were not possible with a send-only OAuth scope, so review works with a preview e-mail to yourself.
- Fixed in this repository: if two **consecutive** vacancies in one e-mail had the **identical** title **and**
  the LLM returned the wrong reference marker, the second one could receive the first one's URL. The company
  check now accepts the company only within the same vacancy block as the title. Regression tests are in
  `tests/parsers/url_association.test.js` and the invented fixture `linkedin_job_alert_02`. On the 16 real alert
  e-mails used during development, the change made no difference to any result (279 checks).
- Token use (measured): about 2.5k DeepSeek tokens per alert e-mail and about 3–4k per cover letter.

## License

[MIT](LICENSE) © 2026 Winston W. The MIT license covers the code and workflow files in this repository. n8n,
DeepSeek, Gmail and Google Sheets are third-party services under their own terms.

## Possible next steps

- Trigger the enrichment and preparation workflows when the previous one finishes, and add an error workflow
- Keep the first score of a vacancy, and report only new vacancies
- Deploy the URL-association fix to the running instance
- Assisted portal applications: fill the form in the user's own browser and stop before the final click

---

## Kurzfassung (Deutsch)

Selbst gehostete n8n-Workflows für meine Werkstudenten-Jobsuche in Berlin. Job-Alert-E-Mails von LinkedIn,
Indeed, XING und Stepstone werden gelesen. DeepSeek extrahiert die Stellen und bewertet sie nach Relevanz. Die
Stellen landen in Google Sheets, dazu kommt ein täglicher HTML-Bericht. Weitere Workflows lesen öffentliche
Stellenseiten aus und bereiten Anschreiben zur manuellen Prüfung vor. Der Versand per E-Mail ist gebaut, aber
deaktiviert. Ohne ausdrückliche Freigabe wird nichts verschickt. Persönliche Daten (Lebenslauf,
Kontaktdaten, Zeugnisse) liegen außerhalb des Repositorys. Das Repository enthält nur Platzhalter und erfundene
Testdaten. Status: privates Ein-Personen-Projekt; drei Workflows wurden im Dezember 2026 im eigenen n8n
zeitgesteuert aktiviert. Technik: n8n (Docker), JavaScript, Python, DeepSeek, Gmail, Google Sheets.
71 automatisierte Tests. Lizenz: MIT.
