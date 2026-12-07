"""Create portal packages for the applications prepared by the latest "Job Application Preparation" run.

Usage (after the 09:00 preparation run; needs N8N_API_KEY in the environment):
  python -I tools/daily_packages.py [executionId]
Reads the execution read-only via the n8n API (latest successful run of the production workflow if no id is
given), merges the prepared packages (Assemble Package output) into the sheet rows read in that run and calls
tools/make_portal_package.py for every row prepared in that run (awaiting_approval / needs_review).
Output: ../Application_Documents/portal_packages/<company>_<title>/ (Anschreiben PDF, CV, Arbeitszeugnisse,
answers.json, README.md with the job link). Nothing is submitted. Console output: counts and folder names.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import n8n_read as R            # noqa: E402  (GET only, localhost only)
import make_portal_package as P  # noqa: E402

PREP_WORKFLOW = os.environ.get("N8N_JOB_PREP_ID", "YOUR_JOB_PREP_ID")   # Job Application Preparation (production)


def main(exec_id=None):
    if not exec_id:
        res = R.get("/executions", workflowId=PREP_WORKFLOW, limit=10, includeData="false")
        ok = [e for e in res["data"] if e["status"] == "success"]
        if not ok:
            sys.exit("no successful preparation run found")
        exec_id = ok[0]["id"]
    e = R.get(f"/executions/{exec_id}", includeData="true")
    rd = e["data"]["resultData"]["runData"]
    rows = {r["json"]["job_key"]: dict(r["json"]) for r in rd["Read Jobs"][0]["data"]["main"][0]}
    prepared = []
    for it in (rd.get("Assemble Package") or [{"data": {"main": [[]]}}])[0]["data"]["main"][0]:
        j = it["json"]
        if j.get("job_key") in rows and j.get("cover_letter") and j.get("application_status") in ("awaiting_approval", "needs_review"):
            rows[j["job_key"]].update({k: j[k] for k in ("cover_letter", "notes", "cv_version", "application_status")})
            prepared.append(j["job_key"])
    if not prepared:
        print(f"execution {exec_id}: no newly prepared applications")
        return
    snap = os.path.join(P.APP_DOCS, "n8n_build", "latest_prep_snapshot.json")   # outside the project
    os.makedirs(os.path.dirname(snap), exist_ok=True)
    json.dump({"data": {"resultData": {"runData": {"Read Jobs": [{"data": {"main": [[{"json": r} for r in rows.values()]]}}]}}}},
              open(snap, "w", encoding="utf-8"), ensure_ascii=False)
    done = 0
    for key in prepared:
        try:
            (folder, pdf, n, missing), = P.build(snap, [key])
            done += 1
            print(f"package: {os.path.basename(folder)} | uploads={n}" + (f" | missing={missing}" if missing else ""))
        except (ValueError, SystemExit, KeyError) as ex:
            print(f"skipped one application ({type(ex).__name__}: {str(ex)[:80]})")
    print(f"execution {exec_id}: {done}/{len(prepared)} packages in {os.path.join(P.APP_DOCS, 'portal_packages')}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
