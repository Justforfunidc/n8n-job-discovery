"""One-off Sheet maintenance via the existing inactive workflow "Register Applications (test)" (no new workflow).

Usage: python -I tools/sheet_maintenance.py <mode> <out_workflow.json> [plan.json]
  snapshot  Read Jobs only (export locally afterwards)
  merge     plan.json {"pairs":[{"keep","remove"}],"reset":[{"job_key","note"}]}: fills EMPTY cells of the kept
            row from the duplicate (status/notes/title/company of the kept row are never replaced, notes appended),
            then deletes the duplicate rows (row numbers from the same fresh read, bottom-up)
  format    column order, frozen header, clipped long text, hidden technical columns, conditional formatting,
            basic filter, filter views "Offene Stellen" / "Meine Bewerbungen"; then write-back check with the
            exact Job Alert v2 upsert node on one row (must leave the sheet unchanged)
  confirm   60-day backfill of application confirmations (src/nodes/confirm_match.js)
Deploy:  python -I tools/n8n_import.py <out_workflow.json> --replace-test <REGISTER_WORKFLOW_ID> ; run with n8n execute.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIRST = ["title", "company", "application_status", "relevance_score", "job_url", "location", "application_date",
         "job_availability", "recommendation", "platform", "cv_version", "cover_letter", "notes", "follow_up_date"]
HIDE = ["job_key", "email_id", "job_checked_at", "requires_verification"]
CLIP = ["cover_letter", "description", "job_details", "notes", "reason"]
CONF_QUERY = ('newer_than:{days}d (subject:(Bewerbung OR Application OR applying OR Eingangsbestätigung OR Bewerbungseingang OR beworben) '
              'OR "application was sent" OR "Bewerbung wurde") -from:jobalerts-noreply@linkedin.com -from:jobalert.indeed.com '
              '-from:match.indeed.com -from:jobs@mail.xing.com -from:jobagent.stepstone.de -in:sent')

FORMAT_CODE = r"""
const meta = $('Get Sheet Info').first().json;
const sheet = meta.sheets.find((s) => s.properties.title === 'Jobs');
const sid = sheet.properties.sheetId;
const header = ($('Get Header').first().json.values || [[]])[0];
const FIRST = __FIRST__, HIDE = __HIDE__, CLIP = __CLIP__;
const target = [...FIRST.filter((c) => header.includes(c)), ...header.filter((c) => !FIRST.includes(c) && c !== 'job_key'), 'job_key'];
const cur = [...header], req = [];
target.forEach((col, i) => {
  const s = cur.indexOf(col);
  if (s !== i) { req.push({ moveDimension: { source: { sheetId: sid, dimension: 'COLUMNS', startIndex: s, endIndex: s + 1 }, destinationIndex: i } });
                 cur.splice(i, 0, cur.splice(s, 1)[0]); }
});
const L = (c) => { let n = cur.indexOf(c) + 1, s = ''; while (n > 0) { const m = (n - 1) % 26; s = String.fromCharCode(65 + m) + s; n = Math.floor((n - 1) / 26); } return s; };
const n = cur.length, all = { sheetId: sid, startRowIndex: 1, endRowIndex: 3000, startColumnIndex: 0, endColumnIndex: n };
const S = `$${L('application_status')}2`, A = `$${L('job_availability')}2`, C = `$${L('job_check')}2`, R = `$${L('reason')}2`;
const rule = (f, rgb) => ({ addConditionalFormatRule: { index: 0, rule: { ranges: [all], booleanRule: {
  condition: { type: 'CUSTOM_FORMULA', values: [{ userEnteredValue: f }] }, format: { backgroundColor: rgb } } } } });
// added at index 0 -> last added wins first: order = closed (grey) > submitted (green) > unconfirmed (yellow) > duplicate (orange)
req.push(rule(`=OR(${S}="possible_duplicate",${S}="duplicate",LEFT(${R},20)="[Mögliches Duplikat")`, { red: 1, green: 0.85, blue: 0.7 }));
req.push(rule(`=OR(${S}="confirmation_review",${S}="check_sent",${S}="sending")`, { red: 1, green: 0.95, blue: 0.6 }));
req.push(rule(`=${S}="submitted"`, { red: 0.78, green: 0.92, blue: 0.79 }));
req.push(rule(`=OR(${A}="closed_confirmed",${C}="expired",${C}="removed")`, { red: 0.85, green: 0.85, blue: 0.85 }));
req.push({ updateSheetProperties: { properties: { sheetId: sid, gridProperties: { frozenRowCount: 1, frozenColumnCount: 2 } },
  fields: 'gridProperties.frozenRowCount,gridProperties.frozenColumnCount' } });
req.push({ repeatCell: { range: { sheetId: sid, startRowIndex: 0, endRowIndex: 1 }, cell: { userEnteredFormat: { textFormat: { bold: true } } },
  fields: 'userEnteredFormat.textFormat.bold' } });
for (const c of CLIP) if (cur.includes(c)) req.push({ repeatCell: { range: { sheetId: sid, startRowIndex: 1, startColumnIndex: cur.indexOf(c), endColumnIndex: cur.indexOf(c) + 1 },
  cell: { userEnteredFormat: { wrapStrategy: 'CLIP' } }, fields: 'userEnteredFormat.wrapStrategy' } });
for (const c of HIDE) if (cur.includes(c)) req.push({ updateDimensionProperties: { range: { sheetId: sid, dimension: 'COLUMNS', startIndex: cur.indexOf(c), endIndex: cur.indexOf(c) + 1 },
  properties: { hiddenByUser: true }, fields: 'hiddenByUser' } });
const full = { sheetId: sid, startRowIndex: 0, startColumnIndex: 0, endColumnIndex: n };
req.push({ setBasicFilter: { filter: { range: full } } });
for (const fv of (sheet.filterViews || [])) if (['Offene Stellen', 'Meine Bewerbungen'].includes(fv.title)) req.push({ deleteFilterView: { filterId: fv.filterViewId } });
const open = `=AND(NOT(OR(${S}="submitted",${S}="duplicate",${S}="check_sent",${S}="sending")),${A}<>"closed_confirmed",${C}<>"expired",${C}<>"removed",$${L('title')}2<>"")`;
req.push({ addFilterView: { filter: { title: 'Offene Stellen', range: full,
  filterSpecs: [{ columnIndex: cur.indexOf('application_status'), filterCriteria: { condition: { type: 'CUSTOM_FORMULA', values: [{ userEnteredValue: open }] } } }],
  sortSpecs: [{ dimensionIndex: cur.indexOf('relevance_score'), sortOrder: 'DESCENDING' }] } } });
req.push({ addFilterView: { filter: { title: 'Meine Bewerbungen', range: full,
  filterSpecs: [{ columnIndex: cur.indexOf('application_status'), filterCriteria: { condition: { type: 'TEXT_EQ', values: [{ userEnteredValue: 'submitted' }] } } }],
  sortSpecs: [{ dimensionIndex: cur.indexOf('application_date'), sortOrder: 'DESCENDING' }] } } });
return [{ json: { requests: req, new_order: cur } }];
"""

MERGE_CODE = r"""
const PLAN = __PLAN__;
const today = new Date().toISOString().slice(0, 10);
const s = (v) => (v === null || v === undefined) ? '' : String(v).trim();
const rows = $input.all().map((i) => i.json);
const by = Object.fromEntries(rows.map((r) => [s(r.job_key), r]));
const out = [], del = [];
const KEEP = new Set(['row_number', 'job_key', 'application_status', 'notes', 'title', 'company']);
for (const p of PLAN.pairs) {
  const k = by[p.keep], r = by[p.remove];
  if (!k || !r) continue;
  const u = { _op: 'update', job_key: k.job_key };
  for (const [c, v] of Object.entries(r)) if (!KEEP.has(c) && !s(k[c]) && s(v)) u[c] = v;
  if (!s(k.application_status) && s(r.application_status)) u.application_status = r.application_status;
  u.notes = [s(k.notes), `merged ${today} with duplicate row (${s(r.title)} – ${s(r.company)}${s(r.location) ? ', ' + s(r.location) : ''})`,
             s(r.notes) ? `notes of merged row: ${s(r.notes)}` : ''].filter(Boolean).join(' | ');
  out.push(u); del.push({ _op: 'delete', row_number: r.row_number, job_key: r.job_key });
}
for (const x of PLAN.reset) { const r = by[x.job_key]; if (r && s(r.application_status) === 'possible_duplicate')
  out.push({ _op: 'update', job_key: r.job_key, application_status: '', notes: [s(r.notes), x.note].filter(Boolean).join(' | ') }); }
del.sort((a, b) => b.row_number - a.row_number);
return [...out, ...del].map((json) => ({ json }));
"""

VERIFY_PICK = r"""
const r = $('Read Before Check').all().map((i) => i.json).find((x) => x.job_url && !x.application_status) || $('Read Before Check').first().json;
const j = { ...r }; delete j.row_number; return [{ json: j }];
"""
VERIFY_CMP = r"""
const a = $('Read Before Check').all().map((i) => i.json), b = $input.all().map((i) => i.json);
const key = (x) => x.job_key; const B = Object.fromEntries(b.map((x) => [key(x), x]));
let diff = 0; const cols = new Set();
for (const x of a) for (const [c, v] of Object.entries(x)) if (String(B[key(x)]?.[c] ?? '') !== String(v ?? '')) { diff++; cols.add(c); }
return [{ json: { rows_before: a.length, rows_after: b.length, changed_cells: diff, changed_columns: [...cols] } }];
"""


def main(mode, out_path, plan_path=None):
    v2 = json.load(open(os.path.join(ROOT, "workflow", "Job Alert v2.json"), encoding="utf-8"))
    n2 = {n["name"]: n for n in v2["nodes"]}
    sheet, gmail = n2["Append or update row in sheet"], n2["Get many messages"]
    doc, sh, cred = sheet["parameters"]["documentId"], sheet["parameters"]["sheetName"], sheet["credentials"]
    nodes, conns = [], {}
    pos = [0]

    def add(name, typ, ver, params, **extra):
        pos[0] += 220
        d = {"parameters": params, "type": typ, "typeVersion": ver, "position": [pos[0], 0],
             "id": f"c1d2e3f4-0000-4000-8000-{len(nodes) + 1:012d}", "name": name}
        d.update(extra)
        nodes.append(d)
        return name

    def link(a, b, idx=0):
        conns.setdefault(a, {"main": []})
        while len(conns[a]["main"]) <= idx:
            conns[a]["main"].append([])
        conns[a]["main"][idx].append({"node": b, "type": "main", "index": 0})

    read = lambda name: add(name, sheet["type"], sheet["typeVersion"], {"operation": "read", "documentId": doc, "sheetName": sh, "options": {}},
                            credentials=cred, executeOnce=True, alwaysOutputData=True)
    update = lambda name: add(name, sheet["type"], sheet["typeVersion"], {"operation": "update", "documentId": doc, "sheetName": sh,
        "columns": {"mappingMode": "autoMapInputData", "value": {}, "matchingColumns": ["job_key"], "schema": []},
        "options": {"handlingExtraData": "ignoreIt"}}, credentials=cred, retryOnFail=True, maxTries=3, waitBetweenTries=5000)
    code = lambda name, js, each=False: add(name, "n8n-nodes-base.code", 2, {"jsCode": js, **({"mode": "runOnceForEachItem"} if each else {})})
    http = lambda name, method, url, body=None: add(name, "n8n-nodes-base.httpRequest", 4.2, {
        "method": method, "url": url, "authentication": "predefinedCredentialType", "nodeCredentialType": "googleSheetsOAuth2Api",
        **({"sendBody": True, "specifyBody": "json", "jsonBody": body} if body else {}), "options": {}},
        credentials={"googleSheetsOAuth2Api": cred["googleSheetsOAuth2Api"]}, executeOnce=True)

    t = add("Manual Trigger", "n8n-nodes-base.manualTrigger", 1, {})
    if mode == "snapshot":
        link(t, read("Read Jobs"))
    elif mode == "merge":
        plan = json.load(open(plan_path, encoding="utf-8"))
        r = read("Read Jobs"); link(t, r)
        c = code("Merge Plan", MERGE_CODE.replace("__PLAN__", json.dumps(plan, ensure_ascii=False))); link(r, c)
        f = add("Update or Delete?", "n8n-nodes-base.if", 2.2, {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
            "conditions": [{"id": "op", "leftValue": "={{ $json._op }}", "rightValue": "update", "operator": {"type": "string", "operation": "equals"}}],
            "combinator": "and"}, "options": {}}); link(c, f)
        link(f, update("Update Kept Rows"), 0)
        link(f, add("Delete Duplicate Rows", sheet["type"], sheet["typeVersion"], {"operation": "delete", "documentId": doc, "sheetName": sh,
            "toDelete": "rows", "startIndex": "={{ $json.row_number }}", "numberToDelete": 1}, credentials=cred), 1)
    elif mode == "format":
        sid = doc["value"]
        a = http("Get Sheet Info", "GET", f"https://sheets.googleapis.com/v4/spreadsheets/{sid}?fields=sheets(properties(sheetId,title),filterViews(filterViewId,title))"); link(t, a)
        h = http("Get Header", "GET", f"https://sheets.googleapis.com/v4/spreadsheets/{sid}/values/Jobs!1:1"); link(a, h)
        c = code("Build Requests", FORMAT_CODE.replace("__FIRST__", json.dumps(FIRST)).replace("__HIDE__", json.dumps(HIDE)).replace("__CLIP__", json.dumps(CLIP))); link(h, c)
        b = http("Apply Formatting", "POST", f"https://sheets.googleapis.com/v4/spreadsheets/{sid}:batchUpdate", "={{ JSON.stringify({ requests: $json.requests }) }}"); link(c, b)
        rb = read("Read Before Check"); link(b, rb)
        p = code("Pick One Row", VERIFY_PICK); link(rb, p)
        up = dict(sheet); up = json.loads(json.dumps(up)); up["name"] = "Write Back (Job Alert v2 mapping)"; up["id"] = "c1d2e3f4-0000-4000-8000-0000000000aa"
        up["position"] = [pos[0] + 220, 0]; nodes.append(up); link(p, up["name"])
        ra = read("Read After Check"); link(up["name"], ra)
        link(ra, code("Compare", VERIFY_CMP))
    elif mode == "confirm":
        r = read("Read Jobs"); link(t, r)
        g = add("Get Confirmations", gmail["type"], gmail["typeVersion"], {"operation": "getAll", "limit": 100, "simple": False,
            "filters": {"q": CONF_QUERY.format(days=60)}, "options": {}}, credentials=gmail["credentials"], executeOnce=True); link(r, g)
        m = code("Match Confirmations", open(os.path.join(ROOT, "src", "nodes", "confirm_match.js"), encoding="utf-8").read()); link(g, m)
        link(m, update("Save Confirmations"))
    wf = {"name": "Register Applications (test)", "active": False, "nodes": nodes, "connections": conns,
          "settings": {"executionOrder": "v1", "timezone": "Europe/Berlin", "availableInMCP": False}}
    json.dump(wf, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"written {mode}: {len(nodes)} nodes")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    main(*sys.argv[1:4])
