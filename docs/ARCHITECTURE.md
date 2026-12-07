# Architecture

## Build pipeline

```
src/nodes/*.js ──┐
workflow/Job Alert.json (original v1 export, base) ──► tools/build_workflow_v2.py ──► workflow/Job Alert v2.json (+ test)
                 │                                     tools/build_details_workflow.py ──► workflow/Job Details Enrichment.json (+ test)
APP_DOCS/ ───────┴──► (profile, contact, documents)    tools/build_application_prep.py ──► workflow/… (placeholders)
 (outside the repo)                                     tools/build_submission.py         └► APP_DOCS/n8n_build/… (deployable, private)
```

- The JavaScript in the Code nodes lives in `src/nodes/`. The build scripts copy it into the workflow JSON, so the
  same code runs in n8n and in the Node tests. The tests execute the node code through `new Function(...)` with
  stubbed n8n globals (`$input`, `$json`, `$()`).
- The project copies in `workflow/` contain placeholders. The deployable versions with your profile, contact
  data and embedded PDFs are written only to `APP_DOCS/n8n_build/`.
- `tools/n8n_import.py` creates new workflows, or replaces inactive test copies and a short allow-list of
  workflows. It can activate only the workflows whose IDs you configure in the environment. The original v1
  export is protected from being overwritten.

## Workflow 1 — Job Alert v2 (discovery)

| Step | Node | Notes |
|---|---|---|
| 1 | Schedule Trigger / Gmail *Get many messages* | query restricted to the alert senders of the four platforms, last day |
| 2 | **Clean & Extract Job Alerts** (`clean_extract.js`) | allow-listed senders only; footer cut; each URL classified: vacancy link → `[JOB_REF_NNN]` marker, anything else removed. `job_refs[]` keeps the canonical URL only for verified public IDs plus a normalized text window around the marker. `job_refs` is not part of the LLM input. |
| 3 | **Basic LLM Chain** + DeepSeek + Structured Output Parser | extracts vacancies and scores them 0–100 against the profile in the prompt; returns `job_ref` per vacancy; retries 3× |
| 4 | Split Out → Filter | one item per vacancy; drops unsuitable locations |
| 5 | **Restore Source Metadata** (`restore_source_metadata.js`) | the ref must exist and be used once, the title line must appear in the ref's window, and the company must belong to the same vacancy block (after that title line, or after the marker before the title repeats). Otherwise the vacancy is recovered only by a *unique* title+company match. Unresolved vacancies get no URL (Gmail link fallback). |
| 6 | Remove Duplicates → Sort → **Read Existing Jobs** → **Preserve Known URLs** (`preserve_known_urls.js`) | matches against the Sheet by canonical URL / job ID, then by normalized title + company + city. Known vacancies are written back unchanged (an empty `job_url` is filled). Uncertain matches are marked "possible duplicate", never dropped. |
| 7 | Google Sheets *Append or update* (key `job_key`) → **Generate Daily Job Report** → Gmail | the report lists new vacancies and possible duplicates separately; job buttons are shown only for allow-listed canonical URLs |

## Workflow 2 — Job Details Enrichment

`Read Jobs → Select For Check (details_select.js) → Fetch Page (HTTP GET, 1 per 20 s) → Parse Page (details_parse.js)
→ DeepSeek extraction → Build Update (details_build_update.js) → Save Details (update by job_key)`

- Only canonical LinkedIn/Indeed URLs are fetched. Rows are rechecked after 24 h (errors) or 7 days, and never once `expired`/`removed`.
- `job_check`: `description_public | expired | removed | access_restricted | rate_limited | unreachable | unknown_layout`.
  `job_availability`: `open_indicated | closed_confirmed | unknown`. Only an explicit closed notice counts as closed.
- `application_email` is set only if exactly one address appears verbatim in the public text next to an
  application keyword. Addresses for support, privacy or upload problems are excluded. It is never taken from LLM output.
- Second branch: **Get Confirmations → Match Confirmations (confirm_match.js) → Save**. It is deterministic: the full
  normalized title plus the company (or a reference number) must appear in a confirmation e-mail before a row
  becomes `submitted`. A title match alone sets `confirmation_review`. A row is never downgraded.

## Workflow 3 — Job Application Preparation

`Read Jobs → Select Jobs (app_select_jobs.js) → Has Identity? → DeepSeek letter → Assemble Package (app_assemble_package.js) → Save Package`

- Selection: empty status only. Rows are skipped if rejected, closed or a duplicate. Duplicates are found by job
  ID, URL or normalized title+company+city across platforms. Rows are ordered by score, then date, up to a limit.
- The prompt contains only the professional profile. Rules forbid invented facts, skill inflation and generic
  phrasing. The letter uses the language of the ad.
- Local checks after the LLM: placeholders, contact data, URLs and phone-like text are stripped. Flags include
  `letter_too_short`, `generic_wording`, `inflated_skill_claim`, `missing_required_document`,
  `availability_uncertain` and others. Any flag → `needs_review`, otherwise `awaiting_approval`.
- Only `application_status, cv_version, cover_letter, notes` are written. Rows that already have a letter are not
  overwritten, unless they are system-prepared `needs_review` rows whose letter fingerprint (`letter_fp`) is
  unchanged. A manual edit therefore blocks regeneration.

## Workflow 4 — Job Application Submission (inactive)

```
approved* ──► verified recipient? ──no──► portal_required
                 │ yes
                 ▼
          preview e-mail to own address ──► preview_sent (+ email_fp)
                                                │ user sets send_approved*
                                                ▼
                       fingerprint unchanged? ──no──► back to approved
                                                │ yes
                                                ▼
                       write "sending" ──► Gmail send ──► SENT confirmed? ──yes──► submitted + date
                                                                  └──no / unclear──► check_sent (never resent)
(* = set only by the user)
```

## Google Sheet statuses

`new` → `awaiting_approval` / `needs_review` → `approved` → `preview_sent` → `send_approved` → `sending` →
`submitted`. Side statuses: `duplicate`, `possible_duplicate`, `portal_required`, `check_sent`,
`confirmation_review`, `reject`.

## Security design

| Risk | Control |
|---|---|
| Prompt injection from e-mails or job pages | inputs are labelled untrusted in the prompts; structured output with JSON schema; no tool access for the model; output is post-processed by deterministic code |
| Tracking or login tokens leaking | all URLs removed before the LLM; only canonical URLs rebuilt from public IDs are stored; leak tests run on fixtures and execution dumps |
| Wrong job link in the tracker | refs are validated against the e-mail's own reference map; recovery requires a unique title+company match; tests check that wrong or shifted refs never produce a wrong URL |
| Personal data in the repository | profile, contact data and documents are read from `APP_DOCS` at build time; project copies hold placeholders; the build refuses a profile section that contains contact data |
| Accidental sending | two separate manual approvals, content fingerprint, `sending` written before send, no automatic retry |
| API key exposure | key only from the environment, never printed; tools accept `localhost` n8n URLs only |
