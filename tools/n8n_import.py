"""Create a NEW, inactive n8n workflow from a local JSON file (standard library only).

Usage:  python -I tools/n8n_import.py "<workflow file>"
Safety: POST /workflows only (create). Refuses if a workflow with the same name exists,
sends no id and never activates. Updates, deletes and activation are not implemented.
"""
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import n8n_read as R  # noqa: E402  (reuses localhost-only BASE and key handling)

# The original v1 export must never be overwritten (instance-specific id, see .env.example).
ORIGINAL_WORKFLOW_ID = os.environ.get("N8N_ORIGINAL_WORKFLOW_ID", "YOUR_ORIGINAL_WORKFLOW_ID")


def replace_test(path, wid):
    """PUT a new version of an existing INACTIVE v2 workflow ('Job Alert v2' or '... (test)') only."""
    w = json.load(open(path, encoding="utf-8"))
    cur = R.get(f"/workflows/{wid}")
    allowed = lambda n: n in ("Job Alert v2", "Job Application Preparation", "Job Details Enrichment", "Job Application Submission") or n.endswith("(test)")
    if wid == ORIGINAL_WORKFLOW_ID or cur.get("active") or not allowed(cur["name"]) or cur["name"] != w["name"]:
        sys.exit("Refusing: only inactive 'Job Alert v2' / '... (test)' workflows with the same name can be replaced")
    body = {"name": w["name"], "nodes": w["nodes"], "connections": w["connections"],
            "settings": w.get("settings") or {}}
    req = urllib.request.Request(f"{R.BASE}/api/v1/workflows/{wid}", method="PUT",
                                 data=json.dumps(body).encode("utf-8"),
                                 headers={"X-N8N-API-KEY": R.api_key(), "Content-Type": "application/json",
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            upd = json.load(r)
    except urllib.error.HTTPError as e:
        R.out(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}")
        sys.exit(1)
    R.out(f"replaced test workflow {upd['id']} | {upd['name']} | active={upd.get('active')} | nodes={len(upd['nodes'])}")


# Workflow ids are instance-specific: set them in the environment (see .env.example).
ACTIVATABLE = {os.environ.get("N8N_JOB_ALERT_V2_ID", "YOUR_JOB_ALERT_V2_ID"): "Job Alert v2",
               os.environ.get("N8N_JOB_DETAILS_ID", "YOUR_JOB_DETAILS_ID"): "Job Details Enrichment",
               os.environ.get("N8N_JOB_PREP_ID", "YOUR_JOB_PREP_ID"): "Job Application Preparation"}   # only explicitly approved workflows


def activate(wid, action="activate"):
    """POST /workflows/{id}/activate|deactivate for an explicitly approved workflow only."""
    if wid not in ACTIVATABLE:
        sys.exit("Refusing: workflow is not on the approved activation list")
    cur = R.get(f"/workflows/{wid}")
    if cur["name"] != ACTIVATABLE[wid]:
        sys.exit("Refusing: name mismatch")
    req = urllib.request.Request(f"{R.BASE}/api/v1/workflows/{wid}/{action}", method="POST", data=b"{}",
                                 headers={"X-N8N-API-KEY": R.api_key(), "Accept": "application/json", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        R.out(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}")
        sys.exit(1)
    R.out(f"{action}d {res['id']} | {res['name']} | active={res.get('active')}")


def main(path):
    w = json.load(open(path, encoding="utf-8"))
    names = set()
    cursor = None
    while True:
        res = R.get("/workflows", limit=100, cursor=cursor)
        names |= {x["name"] for x in res["data"]}
        cursor = res.get("nextCursor")
        if not cursor:
            break
    if w["name"] in names:
        sys.exit(f"Refusing: a workflow named '{w['name']}' already exists")
    body = {"name": w["name"], "nodes": w["nodes"], "connections": w["connections"],
            "settings": w.get("settings") or {}}
    req = urllib.request.Request(f"{R.BASE}/api/v1/workflows", method="POST",
                                 data=json.dumps(body).encode("utf-8"),
                                 headers={"X-N8N-API-KEY": R.api_key(), "Content-Type": "application/json",
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            created = json.load(r)
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")[:300]
        R.out(f"HTTP {e.code}: {msg}")
        sys.exit(1)
    R.out(f"created workflow {created['id']} | {created['name']} | active={created.get('active')} | nodes={len(created['nodes'])}")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in ("--activate", "--deactivate"):
        activate(sys.argv[2], sys.argv[1][2:])
    elif len(sys.argv) == 4 and sys.argv[2] == "--replace-test":
        replace_test(sys.argv[1], sys.argv[3])
    elif len(sys.argv) == 2:
        main(sys.argv[1])
    else:
        sys.exit(__doc__ + "\n  n8n_import.py <file> --replace-test <id>   (only inactive '... (test)' workflows)")
