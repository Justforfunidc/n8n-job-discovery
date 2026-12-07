"""Read-only n8n Public API helper (GET requests only, standard library only).

API key: env var N8N_API_KEY, or a file path in N8N_API_KEY_FILE. Never printed.
Base URL: env var N8N_URL (default http://localhost:5678, localhost only).

All console output passes through tools/sanitize.py (URL templates, token/e-mail/identity
redaction, fail-closed check). Raw mail fields (html, text, textAsHtml, headers, ...) are
never printed. Recipient identity terms are learned from the execution data automatically;
extra terms can be supplied in SANITIZE_TERMS.

Usage (run with `python -I`):
  n8n_read.py workflows                      list workflows (id, name, active, updatedAt)
  n8n_read.py workflow <id> [out.json]       node/connection summary; optional save to file
  n8n_read.py executions <workflowId> [n]    recent execution metadata (no data)
  n8n_read.py nodes <executionId>            per-node status, item counts, errors (no payloads)
  n8n_read.py fields <executionId> <node> <field,field,...> [max_items]
                                             only the listed json fields of one node's output
  n8n_read.py save <executionId> <file>      raw execution JSON to a file OUTSIDE the project
                                             (for local processing only; prints path and size)
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sanitize as S  # noqa: E402

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.environ.get("N8N_URL", "http://localhost:5678").rstrip("/")
if not BASE.startswith(("http://localhost", "http://127.0.0.1")):
    sys.exit("Refusing non-local N8N_URL")

TERMS = S.identity_terms_from_env()


def out(*parts, max_len=S.MAX_STR):
    S.safe_print(*parts, terms=TERMS, max_len=max_len)


def api_key():
    key = os.environ.get("N8N_API_KEY")
    if not key and os.environ.get("N8N_API_KEY_FILE"):
        with open(os.environ["N8N_API_KEY_FILE"], encoding="utf-8") as f:
            key = f.read().strip()
    if not key:
        sys.exit("No API key: set N8N_API_KEY or N8N_API_KEY_FILE")
    return key


def get(path, **params):
    q = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    req = urllib.request.Request(
        f"{BASE}/api/v1{path}" + (f"?{q}" if q else ""),
        method="GET",
        headers={"X-N8N-API-KEY": api_key(), "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def cmd_workflows():
    cursor = None
    while True:
        res = get("/workflows", limit=100, cursor=cursor)
        for w in res["data"]:
            out(f'{w["id"]} | {w["name"]} | active={w["active"]} | updated={w["updatedAt"]}')
        cursor = res.get("nextCursor")
        if not cursor:
            break


def cmd_workflow(wid, dest=None):
    w = get(f"/workflows/{wid}")
    out(f'{w["id"]} | {w["name"]} | active={w["active"]} | versionId={w.get("versionId")} | nodes={len(w["nodes"])}')
    for n in w["nodes"]:
        out(f'  - {n["name"]} [{n["type"]} v{n.get("typeVersion")}]' + (" DISABLED" if n.get("disabled") else ""))
    for src, conns in w["connections"].items():
        for typ, outs in conns.items():
            for o in outs:
                for t in o or []:
                    out(f'  {src} -[{typ}]-> {t["node"]}')
    if dest:
        with open(dest, "w", encoding="utf-8") as f:
            json.dump(w, f, indent=2, ensure_ascii=False)
        print(f"saved workflow -> {os.path.abspath(dest)}")


def cmd_executions(wid, n=10):
    res = get("/executions", workflowId=wid, limit=int(n), includeData="false")
    for e in res["data"]:
        out(f'{e["id"]} | {e["status"]} | mode={e["mode"]} | start={e.get("startedAt")} | stop={e.get("stoppedAt")}')


def run_data(eid):
    global TERMS
    e = get(f"/executions/{eid}", includeData="true")
    rd = (e.get("data") or {}).get("resultData") or {}
    TERMS = S.learn_identity(rd, TERMS)
    return e, rd


def cmd_nodes(eid):
    e, rd = run_data(eid)
    out(f'execution {e["id"]} | {e["status"]} | mode={e["mode"]} | start={e.get("startedAt")}')
    if rd.get("error"):
        err = rd["error"]
        out(f'  WORKFLOW ERROR: {err.get("message")} (node: {(err.get("node") or {}).get("name")})')
    out(f'  lastNodeExecuted: {rd.get("lastNodeExecuted")}')
    for node, runs in (rd.get("runData") or {}).items():
        for i, r in enumerate(runs):
            outs = ((r.get("data") or {}).get("main")) or []
            counts = [len(o or []) for o in outs]
            err = (r.get("error") or {}).get("message")
            out(f'  {node} run{i}: status={r.get("executionStatus")} ms={r.get("executionTime")} items_out={counts}'
                + (f" ERROR={err}" if err else ""))


def check_fields(wanted):
    for f in wanted:
        for part in f.split("."):
            if part.lower() in S.DENY_FIELDS:
                sys.exit(f"Refusing raw mail field '{f}' (denied: {', '.join(sorted(S.DENY_FIELDS))}). "
                         "Process it locally with a sanitizing script instead.")


def cmd_fields(eid, node, fields, max_items=20):
    wanted = [f.strip() for f in fields.split(",") if f.strip()]
    check_fields(wanted)
    _, rd = run_data(eid)
    runs = (rd.get("runData") or {}).get(node)
    if not runs:
        sys.exit("node not in execution")
    for i, r in enumerate(runs):
        for o_idx, outp in enumerate(((r.get("data") or {}).get("main")) or []):
            for k, item in enumerate((outp or [])[: int(max_items)]):
                j = item.get("json", {})
                row = {}
                for f in wanted:
                    v = j
                    for part in f.split("."):
                        v = v.get(part) if isinstance(v, dict) else None
                    row[f] = v
                out(f"run{i} out{o_idx} item{k} paired={json.dumps(item.get('pairedItem'))}", row)


def cmd_save(eid, dest):
    dest_abs = os.path.abspath(dest)
    bad_roots = [PROJECT_ROOT] + [p for p in (os.environ.get("OneDrive"), os.environ.get("OneDriveConsumer")) if p]
    for root in bad_roots:
        if os.path.normcase(dest_abs).startswith(os.path.normcase(os.path.abspath(root)) + os.sep):
            sys.exit("Refusing to save raw execution data inside the project or a OneDrive folder.")
    e = get(f"/executions/{eid}", includeData="true")
    with open(dest_abs, "w", encoding="utf-8") as f:
        json.dump(e, f)
    print(f"saved raw execution {int(eid)} -> {dest_abs} ({os.path.getsize(dest_abs)} bytes; not printed)")


if __name__ == "__main__":
    cmds = {"workflows": cmd_workflows, "workflow": cmd_workflow, "executions": cmd_executions,
            "nodes": cmd_nodes, "fields": cmd_fields, "save": cmd_save}
    if len(sys.argv) < 2 or sys.argv[1] not in cmds:
        sys.exit(__doc__)
    try:
        cmds[sys.argv[1]](*sys.argv[2:])
    except urllib.error.HTTPError as e:
        sys.exit(f"HTTP {e.code}")
    except urllib.error.URLError:
        sys.exit("n8n not reachable")
