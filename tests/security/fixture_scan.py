"""Independent residual scan of sanitized fixtures (second layer after make_fixtures' leak check).

Reports categories and counts only, never values. Used by test_fixtures_clean.py and runnable
directly:  python -I tests/security/fixture_scan.py <fixture_dir>
"""
import json
import os
import re
import sys
from urllib.parse import urlsplit, parse_qsl, unquote
import html as H

URL_RE = re.compile(r"(?i)\bhttps?://[^\s<>\"'`)\]]+")
JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]*")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+*-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
TOKEN_RE = re.compile(r"[A-Za-z0-9_\-~%+/=.]{20,}")
ALLOWED_EMAILS = {"user@example.invalid"}
SENSITIVE_PARAMS = re.compile(r"(?i)token|otp|sig|session|auth|magic|tracking|refid|eid|camk|xkcb|tk$|tmtk|ad$|referrer|rgtk|subid|cid")


def is_synthetic(v):
    return "SYNTH" in v or v == "" or re.fullmatch(r"[x~\-_.=/]*", v) is not None


def opaque(t):
    core = t.strip("._-~=/")
    if len(core) < 20 or "SYNTH" in core or re.search(r"\s", core):
        return False
    if core.startswith(("data:", "base64")):
        return False
    # CSS/HTML vocabulary such as "initial-scale=1.0" or "max-width-600": lower-case words and
    # pure numbers joined by separators; no run mixes letters and digits.
    if core == core.lower() and all(re.fullmatch(r"[a-z]+|\d+", r) for r in re.split(r"[-=.:;_]+", core) if r):
        return False
    d = any(c.isdigit() for c in core)
    a = any(c.isalpha() for c in core)
    return (d and a) or (len(core) >= 32 and any(c.isupper() for c in core[1:]) and any(c.islower() for c in core))


def scan_fixture(fx):
    issues = {}

    def add(k):
        issues[k] = issues.get(k, 0) + 1

    for field in ("subject", "text", "html"):
        s = fx.get(field) or ""
        su = H.unescape(s)
        if JWT_RE.search(su.replace(SYNTH_JWT_PREFIX, "")):
            for m in JWT_RE.finditer(su):
                if "U1lOVEhFVElD" not in m.group(0) and "SYNTHETIC" not in m.group(0):
                    add("jwt")
        for e in EMAIL_RE.findall(su):
            if e.lower() not in ALLOWED_EMAILS:
                add("email")
        for u in URL_RE.findall(su):
            p = urlsplit(u)
            path_tokens = [seg for seg in p.path.split("/") if opaque(seg)]
            for _ in path_tokens:
                add("opaque_path_segment")
            for k, v in parse_qsl(p.query, keep_blank_values=True):
                if SENSITIVE_PARAMS.search(k) and not is_synthetic(v) and k != "jk":
                    add(f"unsynthesized_param")
                if opaque(v) and not is_synthetic(v):
                    add("opaque_param_value")
        for u in UUID_RE.findall(su):
            if u != "00000000-0000-0000-0000-000000000000":
                add("uuid")
        stripped = URL_RE.sub(" ", su)
        # CSS (style blocks, selectors, class names) is layout, not data
        stripped = re.sub(r"(?is)<style\b.*?</style>", " ", stripped)
        stripped = re.sub(r"(?i)\bclass\s*=\s*\"[^\"]*\"", " ", stripped)
        stripped = re.sub(r"(?i)data:[a-z/+.-]+;base64,[A-Za-z0-9+/=]+", " ", stripped)
        for t in TOKEN_RE.findall(stripped):
            if opaque(t):
                add("opaque_token_outside_url")
    return issues


SYNTH_JWT_PREFIX = "eyJhbGciOiJub25lIiwidHlwIjoiSldUIn0."


def scan_dir(d):
    results = {}
    for root, _, files in os.walk(d):
        for f in files:
            if f.endswith(".json") and f != "manifest.json":
                with open(os.path.join(root, f), encoding="utf-8") as fh:
                    results[f] = scan_fixture(json.load(fh))
    return results


if __name__ == "__main__":
    res = scan_dir(sys.argv[1])
    for f, iss in sorted(res.items()):
        print(f"{f:45} {iss or 'clean'}")
