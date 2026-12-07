# Code-node source

n8n Code nodes cannot `require` local files, so the JavaScript for every Code node lives here and the build
scripts in `tools/` copy it into the workflow JSON. The same files are executed by the Node tests.

Rules for these files:

- **Plain JavaScript, no dependencies, no `require`/`import`.** The n8n task-runner sandbox provides no global
  `URL`/`URLSearchParams`, so the code uses its own small URL parser.
- **No URLs from anywhere but the e-mail's own vacancy block.** Store only canonical URLs built from verified
  public IDs. Never store tracking links, login tokens or raw platform URLs.
- Build-time constants (`const LIMIT = 40;`, `const DOCS = [];`, `const CONTACT = {...}`, `const URL_BACKFILL = [];`)
  are replaced by the build scripts. Keep their exact spelling.

| File | Workflow / node |
|---|---|
| `clean_extract.js` | Job Alert v2 / Clean & Extract Job Alerts |
| `restore_source_metadata.js` | Job Alert v2 / Restore Source Metadata |
| `preserve_known_urls.js` | Job Alert v2 / Preserve Known URLs |
| `details_select.js`, `details_parse.js`, `details_build_update.js` | Job Details Enrichment |
| `confirm_match.js` | Job Details Enrichment / Match Confirmations |
| `app_select_jobs.js`, `app_assemble_package.js`, `app_flag_review.js` | Job Application Preparation |
| `sub_select.js`, `sub_build_email.js`, `sub_results.js` | Job Application Submission |

Tests: `node --test "tests/parsers/**/*.test.js"` and `python -I -m unittest discover -s tests/security`.
