"""Build a one-off "Register Applications (test)" workflow that records manually submitted applications.

Usage: python -I tools/build_registration.py <plan.json> <out_workflow.json>
plan.json: {"updates": [{job_key, application_status, notes}], "appends": [{job_key, title, company, location,
            platform, application_status, notes}]}   (notes for updates = existing notes + appended note)
Updates write only the fields given (auto-map, extra fields ignored, never append); appends add new rows.
The workflow is created inactive and run once manually; it contains only job data and notes.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(plan_path, out_path):
    plan = json.load(open(plan_path, encoding="utf-8"))
    v2 = json.load(open(os.path.join(ROOT, "workflow", "Job Alert v2.json"), encoding="utf-8"))
    sheet = [n for n in v2["nodes"] if n["name"] == "Append or update row in sheet"][0]
    doc, sh, cred = sheet["parameters"]["documentId"], sheet["parameters"]["sheetName"], sheet["credentials"]

    def node(name, typ, ver, pos, params, **extra):
        d = {"parameters": params, "type": typ, "typeVersion": ver, "position": pos,
             "id": f"a1b2c3d4-0000-4000-8000-{sum(map(ord, name)) * 7 % 10**12:012d}", "name": name}
        d.update(extra)
        return d

    code = lambda items: "return " + json.dumps([{"json": i} for i in items], ensure_ascii=False) + ";"
    nodes = [
        node("Manual Trigger", "n8n-nodes-base.manualTrigger", 1, [0, 0], {}),
        node("Status Updates", "n8n-nodes-base.code", 2, [220, -100], {"jsCode": code(plan["updates"])}),
        node("New Registrations", "n8n-nodes-base.code", 2, [220, 100], {"jsCode": code(plan["appends"])}),
        node("Update Rows", "n8n-nodes-base.googleSheets", sheet["typeVersion"], [440, -100], {
            "operation": "update", "documentId": doc, "sheetName": sh,
            "columns": {"mappingMode": "autoMapInputData", "value": {}, "matchingColumns": ["job_key"], "schema": []},
            "options": {"handlingExtraData": "ignoreIt"}}, credentials=cred),
        node("Append Rows", "n8n-nodes-base.googleSheets", sheet["typeVersion"], [440, 100], {
            "operation": "append", "documentId": doc, "sheetName": sh,
            "columns": {"mappingMode": "autoMapInputData", "value": {}, "matchingColumns": [], "schema": []},
            "options": {"handlingExtraData": "ignoreIt"}}, credentials=cred),
    ]
    m = lambda n: [[{"node": n, "type": "main", "index": 0}]]
    wf = {"name": "Register Applications (test)", "nodes": nodes, "active": False,
          "connections": {"Manual Trigger": {"main": [[{"node": "Status Updates", "type": "main", "index": 0},
                                                         {"node": "New Registrations", "type": "main", "index": 0}]]},
                          "Status Updates": {"main": m("Update Rows")},
                          "New Registrations": {"main": m("Append Rows")}},
          "settings": {"executionOrder": "v1", "timezone": "Europe/Berlin", "availableInMCP": False}}
    json.dump(wf, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"written {out_path}: {len(plan['updates'])} updates, {len(plan['appends'])} appends")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
