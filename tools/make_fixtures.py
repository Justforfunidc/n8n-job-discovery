"""Build sanitized parser fixtures from raw n8n execution files (standard library only).

Usage (run with `python -I`):
  make_fixtures.py <out_dir> <raw_execution.json> [more.json ...]

Raw execution files must live OUTSIDE the project (see `n8n_read.py save`).
For every allow-listed alert e-mail the script keeps the structure parsers need
(text + HTML layout, vacancy blocks, titles, companies, locations, public job IDs)
and replaces everything personal:
  * every URL is rewritten to a synthetic equivalent with the same host, path shape,
    parameter names and value lengths; values become SYNTH... markers;
  * kept verbatim only: public job IDs (LinkedIn /jobs/view/<id>, Indeed jk=<16 hex>,
    Stepstone /job/<id>) and a small allow-list of non-identifying parameters;
  * login links (magicLink JWTs) become a synthetic JWT; nested redirect URLs are rewritten recursively;
  * recipient identity (address, name, profile slug, greeting name) -> "Testuser";
  * e-mail addresses -> user@example.invalid; Gmail ids -> fixture ids.
Fail closed: after rewriting, every original sensitive value (and its encoded forms) is
searched for in the output. Any hit aborts the run and nothing is written.
Console output: counts only.
"""
import base64
import html
import json
import os
import re
import sys
from urllib.parse import quote, unquote, urlsplit, parse_qsl, urlencode

ALLOWED_SENDERS = {
    "jobalerts-noreply@linkedin.com": ("linkedin", "job_alert"),
    "jobs-noreply@linkedin.com": ("linkedin", "job_alert"),
    "donotreply@match.indeed.com": ("indeed", "match"),
    "donotreply@jobalert.indeed.com": ("indeed", "jobalert"),
    "jobs@mail.xing.com": ("xing", "search_results"),
    "info@jobagent.stepstone.de": ("stepstone", None),
}
SAFE_PARAMS = {"hl", "lang", "locale", "from", "utm_source", "utm_medium", "utm_campaign",
               "radius", "fromage", "distance", "f_TPR", "origin", "fr", "of", "mode", "launch", "source"}
URL_IN_TEXT = re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>\"'`)\]]+")
ENC_URL = re.compile(r"(?i)https?%3A%2F%2F[^\s<>\"'`&]+")
MAILTO = re.compile(r"(?i)mailto:[^\s<>\"'`]+")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+*-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]*")
SYNTH_JWT = ("eyJhbGciOiJub25lIiwidHlwIjoiSldUIn0."
             + base64.urlsafe_b64encode(b'{"purp":"SYNTHETIC-MagicLink","note":"fixture"}').decode().rstrip("=")
             + ".SYNTHETICSIGNATURE")


class LeakError(Exception):
    pass


def synth_like(value, tag="X"):
    """Synthetic replacement: same length, contiguous 'SYNTH<tag>' marker first, then the
    original separator layout (~ - _ . = /) with every other character replaced by 'x'."""
    if not value:
        return value
    marker = f"SYNTH{tag}"
    if len(value) <= len(marker):
        return marker[: max(len(value), 5)]
    rest = re.sub(r"[^~\-_.=/]", "x", value[len(marker):])
    return marker + rest


def is_plain_text(v):
    """Readable words (e.g. 'Berlin', 'technischer innendienst'), never tokens."""
    if not re.fullmatch(r"[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß0-9 \-()/:,.&*+'|\"]{0,249}", v):
        return False
    if re.search(r"\d{4,}", v):
        return False
    words = v.split()
    if len(words) == 1:
        return len(v) <= 15 and not re.search(r"\d", v)
    return all(len(w) <= 25 and not (re.search(r"\d", w) and re.search(r"[A-Za-z]", w)) for w in words)


class Rewriter:
    def __init__(self, terms):
        self.terms = sorted({t for t in terms if len(t) >= 3}, key=len, reverse=True)
        self.originals = set()      # sensitive originals that must not survive
        self.public_ids = {"linkedin": set(), "indeed": set(), "stepstone": set()}
        self._xing_prefix = {}

    def _remember(self, v):
        # values already rewritten by an earlier pass (nested/encoded URLs) are ours, not originals
        if v and len(v) >= 6 and not v.startswith("SYNTH") and v != SYNTH_JWT:
            self.originals.add(v)

    # ---- path -------------------------------------------------------------------------
    def _path(self, host, path):
        segs = path.split("/")
        out, prev = [], ""
        for idx, s in enumerate(segs):
            low = prev.lower()
            if not s:
                out.append(s)
            elif "linkedin.com" in host and low == "view" and re.fullmatch(r"\d{6,}", s):
                self.public_ids["linkedin"].add(s)
                out.append(s)
            elif "stepstone.de" in host and low == "job" and re.fullmatch(r"\d{4,}", s):
                self.public_ids["stepstone"].add(s)
                out.append(s)
            elif "xing.com" in host and low == "m":
                # keep the "per-mail prefix + sequential suffix" structure
                pre, suf = s[:-2], s[-2:]
                syn = self._xing_prefix.setdefault(pre, synth_like(pre, f"XM{len(self._xing_prefix)}"))
                self._remember(pre)
                out.append(syn + suf)
            elif low in ("in", "pub", "profile"):
                self._remember(s)
                out.append("synth-profile")
            elif re.fullmatch(r"[A-Za-z][A-Za-z_.-]{0,23}", s) or re.fullmatch(r"\d{1,4}", s):
                out.append(s)
            else:
                self._remember(s)
                out.append(synth_like(s, "P"))
            prev = s
        return "/".join(out)

    # ---- query ------------------------------------------------------------------------
    def _value(self, host, k, v):
        if k == "jk" and re.fullmatch(r"[0-9a-f]{16}", v):
            self.public_ids["indeed"].add(v)
            return v
        if k.lower() == "returnurl" or re.match(r"(?i)(https?://|/)", v):
            return self.url(v, base_host=host)
        if k.lower() == "magiclink" or JWT_RE.fullmatch(v):
            self._remember(v)
            return SYNTH_JWT
        if k in SAFE_PARAMS and len(v) <= 40 and not (len(v) >= 16 and re.search(r"\d", v))                 and not re.search(r"\d{6,}|[A-Za-z0-9]{20,}", v):
            return self._terms(v)
        if is_plain_text(v):
            # human-readable search terms / locations (shown in the mail body anyway), not tokens
            return self._terms(v)
        self._remember(v)
        return synth_like(v[:60], "Q")

    def url(self, u, base_host=""):
        rel = u.startswith("/")
        p = urlsplit(u if rel or re.match(r"(?i)[a-z]+://", u) else "https://" + u)
        host = (p.hostname or base_host or "").lower()
        if p.username or p.password:
            self._remember(p.username or "")
            self._remember(p.password or "")
        path = self._path(host, p.path)
        q = [(k, self._value(host, k, v)) for k, v in parse_qsl(p.query, keep_blank_values=True)]
        if p.fragment:
            self._remember(p.fragment)
        query = ("?" + urlencode(q, safe="~*")) if q else ""
        if rel:
            return path + query
        scheme = p.scheme if re.match(r"(?i)[a-z]+://", u) else ""
        netloc = host + (f":{p.port}" if p.port else "")
        return (f"{scheme}://" if scheme else "") + netloc + path + query

    def _url_in_markup(self, m):
        raw = m.group(0)
        trail = ""
        while raw and raw[-1] in ".,;:!?":
            trail, raw = raw[-1] + trail, raw[:-1]
        escaped = "&amp;" in raw
        new = self.url(html.unescape(raw))
        if escaped:
            new = new.replace("&", "&amp;")
        return new + trail

    def _terms(self, s):
        for t in self.terms:
            s = re.sub(re.escape(t), "Testuser", s, flags=re.I)
        return s

    def text(self, s):
        if not s:
            return s
        for m in JWT_RE.finditer(s):
            self._remember(m.group(0))
        s = MAILTO.sub("mailto:user@example.invalid", s)
        s = ENC_URL.sub(lambda m: quote(self.url(unquote(m.group(0))), safe=""), s)
        s = URL_IN_TEXT.sub(self._url_in_markup, s)
        s = JWT_RE.sub(SYNTH_JWT, s)
        for m in UUID_RE.finditer(s):
            self._remember(m.group(0))
        s = UUID_RE.sub("00000000-0000-0000-0000-000000000000", s)
        s = EMAIL_RE.sub("user@example.invalid", s)
        return self._terms(s)

    # ---- leak check -------------------------------------------------------------------
    def verify(self, blob):
        hits = 0
        low = blob.lower()
        for v in self.originals:
            forms = {v, quote(v, safe=""), quote(v), html.escape(v), quote(quote(v, safe=""), safe="")}
            if any(f in blob for f in forms if len(f) >= 6):
                hits += 1
        for t in self.terms:
            if t.lower() in low:
                hits += 1
        if JWT_RE.search(blob.replace(SYNTH_JWT, "")):
            hits += 1
        if hits:
            raise LeakError(f"{hits} sensitive value(s) survived sanitization")


def identity_terms(emails):
    terms = set()
    for j in emails:
        for v in (j.get("to") or {}).get("value") or []:
            addr = v.get("address") or ""
            if addr:
                terms |= {addr, addr.split("@")[0]}
            terms |= {p for p in re.split(r"[\s,]+", v.get("name") or "") if len(p) >= 3}
        body = (j.get("text") or "") + (j.get("html") or "")
        for slug in re.findall(r"linkedin\.com/(?:comm/)?in/([^/?\"'\s&]+)", body):
            terms.add(unquote(slug))
            terms |= {p for p in re.split(r"[-_]", unquote(slug)) if len(p) >= 4}
        for g in re.findall(r"(?m)^\s*(?:Hi|Hallo|Hello|Guten Tag)\s+([A-ZÄÖÜ][\w-]{2,})\s*[,!–—]", j.get("text") or ""):
            terms.add(g)
    terms |= {t for t in re.split(r"[,;" + re.escape(os.pathsep) + r"]", os.environ.get("SANITIZE_TERMS", "")) if t}
    return terms


def stepstone_template(text, subject):
    if "Boost your chances" in text:
        return "good_fit_plus_list"
    if "our recommendation" in subject or "it’s a match" in text or "it's a match" in text:
        return "recommendation"
    if "latest matches" in text:
        return "matches_list"
    return "unknown"


def load_emails(paths):
    seen = {}
    for p in paths:
        e = json.load(open(p, encoding="utf-8"))
        rd = e["data"]["resultData"]["runData"]
        for it in rd["Get many messages"][0]["data"]["main"][0]:
            j = it["json"]
            seen.setdefault(j["id"], (e.get("id"), j))
    return list(seen.values())


def load_llm_jobs(paths):
    """email_id -> [{title, company, location}] from the first execution with LLM output (Split Out)."""
    found = {}
    for p in paths:
        rd = json.load(open(p, encoding="utf-8"))["data"]["resultData"]["runData"]
        try:
            clean = rd["Clean & Extract Job Alerts"][0]["data"]["main"][0]
            llm = rd["Basic LLM Chain"][0]["data"]["main"][0]
            split = rd["Split Out"][0]["data"]["main"][0]
        except (KeyError, IndexError, TypeError):
            continue
        per = {}
        for it in split:
            pi = it.get("pairedItem")
            pi = pi[0] if isinstance(pi, list) else pi
            li = llm[pi["item"]].get("pairedItem")
            li = li[0] if isinstance(li, list) else li
            eid = clean[li["item"]]["json"].get("email_id")
            job = it["json"].get("job") or {}
            per.setdefault(eid, []).append({k: job.get(k) for k in ("title", "company", "location")})
        for eid, jobs in per.items():
            found.setdefault(eid, jobs)
    return found


def build(out_dir, paths):
    emails = load_emails(paths)
    llm_jobs = load_llm_jobs(paths)
    terms = identity_terms([j for _, j in emails])
    fixtures, skipped, counters = [], 0, {}
    for exec_id, j in emails:
        sender = (((j.get("from") or {}).get("value") or [{}])[0].get("address") or "").lower()
        if sender not in ALLOWED_SENDERS:
            skipped += 1
            continue
        platform, template = ALLOWED_SENDERS[sender]
        rw = Rewriter(terms)
        for k in ("id", "threadId", "messageId"):
            rw._remember(str(j.get(k) or ""))
        text, body = j.get("text") or "", j.get("html") or ""
        if platform == "stepstone":
            template = stepstone_template(text, j.get("subject") or "")
        counters[(platform, template)] = counters.get((platform, template), 0) + 1
        fid = f"{platform}_{template}_{counters[(platform, template)]:02d}"
        fx = {
            "fixture_id": fid,
            "platform": platform,
            "template": template,
            "sender": sender,
            "subject": rw.text(j.get("subject") or ""),
            "date": (j.get("date") or "")[:10],
            "source": f"n8n execution {exec_id}, sanitized by tools/make_fixtures.py",
            "email_id": f"fixture-{fid}",
            "text": rw.text(text),
            "html": rw.text(body),
            "public_job_ids": {k: sorted(v) for k, v in rw.public_ids.items() if v},
            # real DeepSeek extraction of this e-mail (title/company/location only), for association tests
            "observed_llm_jobs": [{k: rw.text(v) if isinstance(v, str) else v for k, v in jb.items()}
                                  for jb in llm_jobs.get(j.get("id"), [])],
        }
        blob = json.dumps(fx, ensure_ascii=False)
        rw.verify(blob)
        rw.verify(json.dumps(fx, ensure_ascii=True))
        fixtures.append(fx)
    # all checks passed -> write
    os.makedirs(out_dir, exist_ok=True)
    manifest = []
    for fx in fixtures:
        d = os.path.join(out_dir, fx["platform"])
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, fx["fixture_id"] + ".json"), "w", encoding="utf-8") as f:
            json.dump(fx, f, ensure_ascii=False, indent=1)
        manifest.append({"fixture_id": fx["fixture_id"], "platform": fx["platform"], "template": fx["template"],
                         "public_job_ids": sum(len(v) for v in fx["public_job_ids"].values())})
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1)
    return manifest, skipped


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    try:
        manifest, skipped = build(sys.argv[1], sys.argv[2:])
    except LeakError as e:
        sys.exit(f"ABORTED, nothing written: {e}")
    for m in manifest:
        print(f'{m["fixture_id"]:40} public_ids={m["public_job_ids"]}')
    print(f"fixtures={len(manifest)} skipped_non_allowlisted={skipped}")
