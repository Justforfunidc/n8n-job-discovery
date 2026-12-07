"""Build the "Job Application Submission" workflow (standard library only).

Outputs
  workflow/Job Application Submission.json                  project copy: no documents, no addresses
  <APP_DOCS>/n8n_build/Job Application Submission.json      deployable (documents embedded), inactive
  <APP_DOCS>/n8n_build/Job Application Submission (test).json  TEST_MODE: max 3, recipient = own address,
                                                            no Sheet writes, plus a duplicate-send check
Documents come from <APP_DOCS>/document_registry.json (CVs + Arbeitszeugnisse), embedded as base64 into the
"Build Email" Code node (the n8n container cannot read host files). Gmail send credential reused from Job Alert v2.
Usage: python -I tools/build_submission.py
"""
import base64
import copy
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DOCS = os.environ.get("APP_DOCS") or os.path.join(os.path.dirname(ROOT), "Application_Documents")
NAME = "Job Application Submission"


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def docs_payload(contact_name):
    reg = json.load(open(os.path.join(APP_DOCS, "document_registry.json"), encoding="utf-8"))
    out = {}
    for d in reg["documents"]:
        name = (f"Lebenslauf_{contact_name}.pdf" if d["type"] == "cv"
                else f"Arbeitszeugnis_{d['id'].split('_', 1)[1]}.pdf")
        with open(os.path.join(APP_DOCS, d["path"]), "rb") as f:
            out[d["id"]] = {"fileName": name, "mimeType": "application/pdf", "b64": base64.b64encode(f.read()).decode()}
    return out


def results(mode):
    return read("src/nodes/sub_results.js").replace("const MODE = 'preview';", f"const MODE = '{mode}';")


def build(test=False, docs=None, test_recipient=""):
    v2 = json.load(open(os.path.join(ROOT, "workflow", "Job Alert v2.json"), encoding="utf-8"))
    n2 = {n["name"]: n for n in v2["nodes"]}
    sheet, gmail_send_node = n2["Append or update row in sheet"], n2["Send a message"]

    def node(name, typ, ver, pos, params, **extra):
        d = {"parameters": params, "type": typ, "typeVersion": ver, "position": pos,
             "id": f"9c3d4e5f-0000-4000-8000-{sum(map(ord, name)) * 104729 % 10**12:012d}", "name": name}
        d.update(extra)
        return d

    def save(name, pos):   # update only existing columns (extra fields ignored), never append rows
        return node(name, "n8n-nodes-base.googleSheets", sheet["typeVersion"], pos, {
            "operation": "update", "documentId": sheet["parameters"]["documentId"],
            "sheetName": sheet["parameters"]["sheetName"],
            "columns": {"mappingMode": "autoMapInputData", "value": {}, "matchingColumns": ["job_key"], "schema": []},
            "options": {"handlingExtraData": "ignoreIt"}}, credentials=sheet["credentials"],
            retryOnFail=True, maxTries=3, waitBetweenTries=5000, disabled=test)

    def gmail_send(name, pos, final):
        # Gmail "send" (the existing credential's permission). Final send: no retry, errors kept as output
        # so an unclear result becomes check_sent instead of a second send.
        extra = {"onError": "continueRegularOutput"} if final else {"retryOnFail": False}
        return node(name, "n8n-nodes-base.gmail", gmail_send_node["typeVersion"], pos, {
            "sendTo": "={{ $json.to }}", "subject": "={{ $json.subject }}", "emailType": "text",
            "message": "={{ $json.body }}",
            "options": {"appendAttribution": False,
                        "attachmentsUi": {"attachmentsBinary": [{"property": "={{ $json.attachment_props }}"}]}}},
            credentials=gmail_send_node["credentials"], **extra)

    own = test_recipient
    select = (read("src/nodes/sub_select.js").replace("const OWN_ADDRESS = '';", f"const OWN_ADDRESS = {json.dumps(own)};"))
    email_code = read("src/nodes/sub_build_email.js")
    if docs:
        email_code = email_code.replace("const DOCS = {};", "const DOCS = " + json.dumps(docs) + ";", 1)
    if test:
        select = select.replace("const LIMIT = 10;", "const LIMIT = 3;").replace("const TEST_MODE = false;", "const TEST_MODE = true;")
        email_code = email_code.replace("const TEST_MODE = false;", "const TEST_MODE = true;")
    preview_code = email_code
    final_code = email_code.replace("const PREVIEW = true;", "const PREVIEW = false;")

    cond = lambda v: {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                                     "conditions": [{"id": f"a-{v}", "leftValue": "={{ $json.action }}", "rightValue": v,
                                                     "operator": {"type": "string", "operation": "equals"}}],
                                     "combinator": "and"}, "renameOutput": True, "outputKey": v}
    nodes = [
        node("Manual Trigger", "n8n-nodes-base.manualTrigger", 1, [0, 0], {}),
        node("Read Jobs", "n8n-nodes-base.googleSheets", sheet["typeVersion"], [220, 0],
             {"operation": "read", "documentId": sheet["parameters"]["documentId"],
              "sheetName": sheet["parameters"]["sheetName"], "options": {}}, credentials=sheet["credentials"]),
        node("Select Submissions", "n8n-nodes-base.code", 2, [440, 0], {"jsCode": select}),
        node("Route", "n8n-nodes-base.switch", 3.2, [660, 0],
             {"rules": {"values": [cond("preview"), cond("send"), cond("flag")]}, "options": {}}),
        node("Build Email", "n8n-nodes-base.code", 2, [880, -200], {"mode": "runOnceForEachItem", "jsCode": preview_code}),
        gmail_send("Send Preview (own address)", [1100, -200], False),
        node("Preview Result", "n8n-nodes-base.code", 2, [1320, -200], {"mode": "runOnceForEachItem", "jsCode": results("preview")}),
        node("Prepare Sending", "n8n-nodes-base.code", 2, [880, 0], {"mode": "runOnceForEachItem", "jsCode": results("sending")}),
        save("Save Sending State", [1100, 0]),
        node("Build Final Email", "n8n-nodes-base.code", 2, [1320, 0], {"mode": "runOnceForEachItem", "jsCode": final_code}),
        gmail_send("Send Application", [1540, 0], True),
        node("Send Result", "n8n-nodes-base.code", 2, [1760, 0], {"mode": "runOnceForEachItem", "jsCode": results("sent")}),
        node("Flag Result", "n8n-nodes-base.code", 2, [880, 200], {"mode": "runOnceForEachItem", "jsCode": results("flag")}),
        save("Save Result", [1980, 0]),
    ]
    m = lambda n: [[{"node": n, "type": "main", "index": 0}]]
    connections = {
        "Manual Trigger": {"main": m("Read Jobs")},
        "Read Jobs": {"main": m("Select Submissions")},
        "Select Submissions": {"main": m("Route")},
        "Route": {"main": [[{"node": "Build Email", "type": "main", "index": 0}],
                           [{"node": "Prepare Sending", "type": "main", "index": 0}],
                           [{"node": "Flag Result", "type": "main", "index": 0}]]},
        "Build Email": {"main": m("Send Preview (own address)")},
        "Send Preview (own address)": {"main": m("Preview Result")},
        "Preview Result": {"main": m("Save Result")},
        "Prepare Sending": {"main": m("Save Sending State")},
        "Save Sending State": {"main": m("Build Final Email")},
        "Build Final Email": {"main": m("Send Application")},
        "Send Application": {"main": m("Send Result")},
        "Send Result": {"main": m("Save Result")},
        "Flag Result": {"main": m("Save Result")},
    }
    if test:
        # Test: preview -> (simulated user approval) -> final send; every e-mail goes to the own address.
        connections["Preview Result"] = {"main": m("Prepare Sending")}
    settings = dict(v2.get("settings") or {})
    settings["availableInMCP"] = False
    return {"name": NAME + (" (test)" if test else ""), "nodes": nodes, "connections": connections,
            "settings": settings, "active": False}


def write(path, wf):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(wf, f, indent=2, ensure_ascii=False)
    print("written", path, f"({os.path.getsize(path) // 1024} KB)")


def main():
    write(os.path.join(ROOT, "workflow", f"{NAME}.json"), build())
    contact = json.load(open(os.path.join(APP_DOCS, "candidate_contact.json"), encoding="utf-8"))
    docs = docs_payload(contact["name"])
    out = os.path.join(APP_DOCS, "n8n_build")
    write(os.path.join(out, f"{NAME}.json"), build(False, docs, contact["email"]))
    write(os.path.join(out, f"{NAME} (test).json"), build(True, docs, contact["email"]))


if __name__ == "__main__":
    main()
