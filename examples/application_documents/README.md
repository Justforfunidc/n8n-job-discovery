# Example `Application_Documents` folder (invented data)

The application workflows never store personal data inside the project. The build tools read it from a
separate folder, `APP_DOCS` (default: `../Application_Documents`, next to the project folder), and inject it
only into the *deployable* workflow files under `APP_DOCS/n8n_build/`.

This folder shows the expected structure with **invented** data (Max Mustermann, placeholder PDFs).
Copy it outside the repository, replace the content with your own and point `APP_DOCS` to it:

```bash
cp -r examples/application_documents ../Application_Documents
export APP_DOCS=../Application_Documents      # PowerShell: $env:APP_DOCS = "..\Application_Documents"
```

| File | Used by | Content |
|---|---|---|
| `Candidate_Profile.md` | `build_application_prep.py` | Professional profile. Only the part **before** `## CV versions` is sent to the LLM; the build refuses if it contains e-mail addresses, phone numbers, links or street addresses. |
| `candidate_contact.json` | prep / submission / portal packages | Name and contact details, inserted locally into letters (never sent to the LLM). |
| `document_registry.json` | prep / submission / portal packages | CV variants A/B/C and supporting documents with relevance per CV variant. |
| `portal_answers.json` | `make_portal_package.py` | Answers for typical application-portal form fields. |
| `CV/`, `Certificate/` | submission / portal packages | The PDF files listed in the registry (here: one-page placeholders). |
