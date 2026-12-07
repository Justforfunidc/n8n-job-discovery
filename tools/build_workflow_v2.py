"""Build workflow/Job Alert v2.json from the original export (never modified).

Changes (Session 3.2, URL association):
  * Clean & Extract Job Alerts  <- src/nodes/clean_extract.js  (JOB_REF markers + reference map)
  * Restore Source Metadata     <- src/nodes/restore_source_metadata.js (validated ref -> canonical URL)
  * Basic LLM Chain prompt      + rule: return job_ref per vacancy
  * Structured Output Parser    + job_ref (string|null, required)
  * Sheets mapping              job_url column re-enabled (canonical URL or empty)
  * Daily report                + "Stellenanzeige öffnen" button for allow-listed canonical URLs
  * workflow id/versionId removed, name "Job Alert v2", inactive -> imports as a NEW workflow
Usage: python -I tools/build_workflow_v2.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "workflow", "Job Alert.json")
DST = os.path.join(ROOT, "workflow", "Job Alert v2.json")
DST_TEST = os.path.join(ROOT, "workflow", "Job Alert v2 (test).json")

PROMPT_RULES = """
11. The email text contains reference markers such as
    [JOB_REF_001]. A marker belongs to the vacancy whose
    title appears before it and after the previous marker.
    For every vacancy, set job_ref to exactly that marker
    (for example "JOB_REF_001"). Use null if no marker
    belongs to the vacancy. Never invent, reuse or guess
    markers, and never output URLs.
"""

REPORT_FN_ANCHOR = "// Report date"
REPORT_FN = """// Only allow canonical job URLs built from verified public job IDs
function jobUrlLink(url) {
  return /^https:\\/\\/(www\\.linkedin\\.com\\/jobs\\/view\\/\\d+\\/|de\\.indeed\\.com\\/viewjob\\?jk=[0-9a-f]{16})$/
    .test(url || "") ? escapeHtml(url) : null;
}

"""
REPORT_LINK_ANCHOR = "  const link = gmailLink(job.gmail_url);"
REPORT_BUTTON_ANCHOR = "      ${link ? `"
REPORT_BUTTON = """      ${jobLink ? `
      <a href="${jobLink}"
         style="
           display:inline-block;
           background:#15803d;
           color:white;
           padding:10px 16px;
           border-radius:5px;
           text-decoration:none;
           margin-right:8px;
         ">
        Stellenanzeige öffnen
      </a>` : ""}

"""


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def replace_once(s, old, new):
    if s.count(old) != 1:
        sys.exit(f"anchor not unique/found: {old[:50]!r}")
    return s.replace(old, new)


def main():
    w = json.load(open(SRC, encoding="utf-8"))
    nodes = {n["name"]: n for n in w["nodes"]}

    nodes["Clean & Extract Job Alerts"]["parameters"]["jsCode"] = read("src/nodes/clean_extract.js")
    nodes["Restore Source Metadata"]["parameters"]["jsCode"] = read("src/nodes/restore_source_metadata.js")

    msg = nodes["Basic LLM Chain"]["parameters"]["messages"]["messageValues"][0]
    msg["message"] = replace_once(msg["message"], "10. Return structured JSON only.\n",
                                  "10. Return structured JSON only.\n" + PROMPT_RULES)

    parser = nodes["Structured Output Parser"]["parameters"]
    schema = json.loads(parser["inputSchema"])
    item = schema["properties"]["jobs"]["items"]
    item["properties"]["job_ref"] = {"type": ["string", "null"]}
    # Prompt says "use null for unknown values"; exec 73 failed on category=null. Allow null.
    for k in ("title", "company", "category"):
        item["properties"][k] = {"type": ["string", "null"]}
    # Transient/format failures of one e-mail must not kill the whole run.
    nodes["Basic LLM Chain"].update({"retryOnFail": True, "maxTries": 3, "waitBetweenTries": 2000})
    if "job_ref" not in item["required"]:
        item["required"].append("job_ref")
    parser["inputSchema"] = json.dumps(schema, indent=2)

    cols = nodes["Append or update row in sheet"]["parameters"]["columns"]
    cols["value"]["job_url"] = "={{ $json.job_url || '' }}"
    for c in cols["schema"]:
        if c["id"] == "job_url":
            c["removed"] = False

    rep = nodes["Generate Daily Job Report"]["parameters"]
    code = rep["jsCode"]
    code = replace_once(code, REPORT_FN_ANCHOR, REPORT_FN + REPORT_FN_ANCHOR)
    code = replace_once(code, REPORT_LINK_ANCHOR, REPORT_LINK_ANCHOR + "\n  const jobLink = jobUrlLink(job.job_url);")
    code = replace_once(code, REPORT_BUTTON_ANCHOR, REPORT_BUTTON + REPORT_BUTTON_ANCHOR)
    # Only genuinely new vacancies in the main list; possible duplicates in a separate section.
    code = replace_once(code, "const jobs = $input.all().map(item => item.json);",
        "const all = $('Preserve Known URLs').all().map(item => item.json).filter(j => j.is_new);\n"
        "const jobs = all.filter(j => !j.possible_duplicate_of);\n"
        "const possibleDuplicates = all.filter(j => j.possible_duplicate_of);")
    code = replace_once(code, '  ${jobCards || "<p>Keine passenden Stellen gefunden.</p>"}',
        '  ${jobCards || "<p>Keine passenden Stellen gefunden.</p>"}\n\n'
        '  ${possibleDuplicates.length ? `<div style="background:#fff7ed;border:1px solid #fdba74;border-radius:8px;padding:20px;margin-bottom:16px;">'
        '<h2 style="margin-top:0;">Mögliche Duplikate – bitte prüfen (${possibleDuplicates.length})</h2>'
        '<p>Ähnlich zu einer Stelle mit bestehendem Bewerbungsstatus. In der Tabelle angelegt, aber nicht automatisch zusammengeführt.</p>'
        '${possibleDuplicates.map(j => { const jl = jobUrlLink(j.job_url); const gl = gmailLink(j.gmail_url); '
        'return `<p><b>${escapeHtml(j.title)}</b> – ${escapeHtml(j.company)} (${Number(j.relevance_score || 0)}/100)<br>'
        'ähnlich zu: ${escapeHtml(j.possible_duplicate_of)}<br>'
        '${jl ? `<a href="${jl}">Stellenanzeige öffnen</a>` : ""}${jl && gl ? " · " : ""}${gl ? `<a href="${gl}">Originale Job-E-Mail öffnen</a>` : ""}</p>`; }).join("")}'
        '</div>` : ""}')
    rep["jsCode"] = code

    # Never let an empty job_url overwrite a stored valid URL:
    # Sort -> Read Existing Jobs (read-only, once) -> Preserve Known URLs -> Append or update row
    sheet = nodes["Append or update row in sheet"]
    sx, sy = sheet["position"]
    read_node = {
        "parameters": {"operation": "read", "documentId": sheet["parameters"]["documentId"],
                       "sheetName": sheet["parameters"]["sheetName"], "options": {}},
        "type": "n8n-nodes-base.googleSheets", "typeVersion": sheet["typeVersion"],
        "position": [sx, sy + 220], "id": "6f0c1a52-1b7e-4d0e-9a51-3c2f5e7d9a01",
        "name": "Read Existing Jobs", "executeOnce": True, "alwaysOutputData": True,
        "credentials": sheet.get("credentials", {}),
    }
    preserve_node = {
        "parameters": {"jsCode": read("src/nodes/preserve_known_urls.js")},
        "type": "n8n-nodes-base.code", "typeVersion": 2,
        "position": [sx + 220, sy + 220], "id": "6f0c1a52-1b7e-4d0e-9a51-3c2f5e7d9a02",
        "name": "Preserve Known URLs",
    }
    w["nodes"] += [read_node, preserve_node]
    conn = w["connections"]
    if conn["Sort by relevance"]["main"][0][0]["node"] != "Append or update row in sheet":
        sys.exit("unexpected Sort connection")
    conn["Sort by relevance"]["main"] = [[{"node": "Read Existing Jobs", "type": "main", "index": 0}]]
    conn["Read Existing Jobs"] = {"main": [[{"node": "Preserve Known URLs", "type": "main", "index": 0}]]}
    conn["Preserve Known URLs"] = {"main": [[{"node": "Append or update row in sheet", "type": "main", "index": 0}]]}

    # Session 4.4: production retrieves up to 50 alert e-mails per daily run.
    nodes["Get many messages"]["parameters"]["limit"] = 50

    w["name"] = "Job Alert v2"
    w["active"] = False
    for k in ("id", "versionId"):
        w.pop(k, None)

    with open(DST, "w", encoding="utf-8") as f:
        json.dump(w, f, indent=2, ensure_ascii=False)
    print(f"written {os.path.relpath(DST, ROOT)}")

    # Test variant: 5 mails, no Sheets write, no Gmail send.
    t = json.loads(json.dumps(w))
    tn = {n["name"]: n for n in t["nodes"]}
    # Non-LinkedIn senders only (LinkedIn was verified live in exec 72), last 2 days.
    tn["Get many messages"]["parameters"]["limit"] = 10
    tn["Get many messages"]["parameters"]["filters"]["q"] = (
        "newer_than:2d {from:donotreply@match.indeed.com from:donotreply@jobalert.indeed.com "
        "from:jobs@mail.xing.com from:info@jobagent.stepstone.de}")
    tn["Append or update row in sheet"]["disabled"] = True
    tn["Send a message"]["disabled"] = True
    gx, gy = tn["Get many messages"]["position"]
    t["nodes"].append({"parameters": {}, "type": "n8n-nodes-base.manualTrigger", "typeVersion": 1,
                       "position": [gx - 220, gy + 200], "id": "6f0c1a52-1b7e-4d0e-9a51-3c2f5e7d9a03",
                       "name": "Manual Test Trigger"})
    t["connections"]["Manual Test Trigger"] = {"main": [[{"node": "Get many messages", "type": "main", "index": 0}]]}
    t["name"] = "Job Alert v2 (test)"
    with open(DST_TEST, "w", encoding="utf-8") as f:
        json.dump(t, f, indent=2, ensure_ascii=False)
    print(f"written {os.path.relpath(DST_TEST, ROOT)}")


if __name__ == "__main__":
    main()
