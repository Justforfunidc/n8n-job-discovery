"""Build an unambiguous job_key -> canonical job URL list from saved Job Alert v2 executions.

Usage: python -I tools/url_backfill.py <out.json> <sheet_exec.json> <v2_exec.json> [more v2 execs ...]
  sheet_exec.json : any saved execution containing a full sheet read ("Read Jobs" or "Read Existing Jobs")
  v2_exec.json    : saved Job Alert v2 (or test) executions with "Restore Source Metadata" output
Keeps a pair only if the job_key maps to exactly one canonical URL AND that URL maps to exactly one job_key,
the job_key exists in the sheet, and the sheet's job_url cell is still empty. Prints counts only.
The enrichment workflow additionally verifies page title/company before writing the URL.
"""
import json
import re
import sys
import unicodedata
from collections import defaultdict

CANONICAL = re.compile(r"^https://(www\.linkedin\.com/jobs/view/\d+/|de\.indeed\.com/viewjob\?jk=[0-9a-f]{16})$")


def job_key(t, c, l):   # same expression as the Sheets mapping of Job Alert v2
    return "|".join(re.sub(r"\s+", " ", unicodedata.normalize("NFKC", v or "").lower().strip()) for v in (t, c, l))


def run_data(path):
    return json.load(open(path, encoding="utf-8"))["data"]["resultData"]["runData"]


def main(out, sheet_exec, v2_execs):
    rd = run_data(sheet_exec)
    node = "Read Jobs" if "Read Jobs" in rd else "Read Existing Jobs"
    sheet = {r["json"].get("job_key"): r["json"] for r in rd[node][0]["data"]["main"][0]}
    key_urls, url_keys = defaultdict(set), defaultdict(set)
    for p in v2_execs:
        rd = run_data(p)
        if "Restore Source Metadata" not in rd:
            continue
        for it in rd["Restore Source Metadata"][0]["data"]["main"][0]:
            j = it["json"]
            if j.get("job_url") and CANONICAL.match(j["job_url"]):
                k = job_key(j.get("title"), j.get("company"), j.get("location"))
                key_urls[k].add(j["job_url"])
                url_keys[j["job_url"]].add(k)
    pairs, ambiguous, not_in_sheet, has_url = [], 0, 0, 0
    for k, urls in key_urls.items():
        if len(urls) != 1 or len(url_keys[next(iter(urls))]) != 1:
            ambiguous += 1
            continue
        if k not in sheet:
            not_in_sheet += 1
            continue
        if (sheet[k].get("job_url") or "").strip():
            has_url += 1
            continue
        pairs.append({"job_key": k, "job_url": next(iter(urls))})
    json.dump(pairs, open(out, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"candidates={len(key_urls)} backfill={len(pairs)} ambiguous={ambiguous} not_in_sheet={not_in_sheet} already_has_url={has_url}")


if __name__ == "__main__":
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
