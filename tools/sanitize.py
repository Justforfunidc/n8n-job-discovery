"""Output sanitizer for diagnostic tools (standard library only).

Everything a diagnostic tool prints must go through `safe_print` / `safe_render`.
Pipeline: decode HTML/percent encodings -> replace URLs with structural templates
(host + path shape + query *names*, never values) -> redact JWTs, bearer tokens,
key=value secrets, e-mail addresses, long opaque tokens, identity terms and known
secrets -> `assert_clean` re-checks the result. If the check fails, nothing is
printed and the process exits (fail closed).
"""
import html
import json
import os
import re
import sys
from urllib.parse import unquote, urlsplit, parse_qsl

MAX_STR = 300

# Field names whose *values* are never shown (raw mail bodies, headers).
DENY_FIELDS = {"html", "text", "textashtml", "headers", "raw", "payload", "body"}

# Field names whose values are always redacted (secrets of any kind).
_SENSITIVE_KEY_PARTS = ("token", "secret", "password", "passwd", "apikey", "api_key", "api-key",
                        "cookie", "session", "authorization", "credential", "magiclink", "otp",
                        "signature", "bearer", "privatekey", "private_key")
_SENSITIVE_KEY_EXACT = {"sid", "sig", "auth", "midsig", "jwt", "x-n8n-api-key", "key_value"}

URL_RE = re.compile(r"(?i)\b(?:https?|ftp)://[^\s<>\"'`]+|\bwww\.[a-z0-9-]+\.[a-z]{2,}[^\s<>\"'`]*")
ENC_URL_RE = re.compile(r"(?i)https?%3A%2F%2F[^\s<>\"'`&]+")
JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]*")
BEARER_RE = re.compile(r"(?i)\b(bearer|basic|token)\s+[A-Za-z0-9_\-.=~+/]{8,}")
_KV_KEYS = (r"(?:[a-z]*token|otp[a-z]*|sid|session[_-]?id|sessionid|auth|authorization|api[_-]?key|apikey|"
            r"magic[_-]?link|mid[_-]?sig|sig|signature|secret|client[_-]?secret|password|passwd|cookie|jwt)")
KV_RE = re.compile(r"(?i)\b(" + _KV_KEYS + r")\b(\s*[=:]\s?)[\"']?([^\s&\"',;<>]+)")
KV_STRICT_RE = re.compile(r"(?i)\b(" + _KV_KEYS + r")\b[=:][\"']?(?!<)[^\s&\"',;<>]+")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+*-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
# Opaque tokens: >=20 chars with a digit and a letter, or >=32 base64-ish chars with inner upper case.
LONGTOK_RE = re.compile(r"[A-Za-z0-9_\-~%+/=.]{20,}")
URL_TMPL_RE = re.compile(r"<URL [^<>\s]*(?:<[A-Z]+>[^<>\s]*)*>")
PLACEHOLDER_RE = re.compile(r"<[A-Z_]+(?: [^<>\s]{0,40})?>")


class SanitizationError(Exception):
    pass


def _is_opaque(tok):
    core = tok.strip("._-~=/")
    if len(core) < 20:
        return False
    if re.fullmatch(r"(?:[A-Za-z_]+=)?\d{4}-\d{2}-\d{2}(?:T\d{2}(?::\d{2}){0,2}(?:\.\d+)?Z?)?", core):
        return False  # ISO timestamps
    has_d = any(c.isdigit() for c in core)
    has_a = any(c.isalpha() for c in core)
    if has_d and has_a:
        return True
    return len(core) >= 32 and any(c.isupper() for c in core[1:]) and any(c.islower() for c in core)


def known_secrets():
    vals = []
    k = os.environ.get("N8N_API_KEY")
    if k:
        vals.append(k)
    f = os.environ.get("N8N_API_KEY_FILE")
    if f and os.path.isfile(f):
        try:
            with open(f, encoding="utf-8") as fh:
                v = fh.read().strip()
                if v:
                    vals.append(v)
        except OSError:
            pass
    vals += [t for t in os.environ.get("SANITIZE_SECRETS", "").split(os.pathsep) if t]
    return [v for v in vals if len(v) >= 6]


def identity_terms_from_env():
    return [t for t in re.split(r"[,;" + re.escape(os.pathsep) + r"]", os.environ.get("SANITIZE_TERMS", "")) if len(t) >= 3]


def learn_identity(obj, terms=None):
    """Collect recipient identity terms (address, local part, name parts) from Gmail-like `to` fields."""
    terms = set(terms or [])

    def walk(o):
        if isinstance(o, dict):
            to = o.get("to")
            if isinstance(to, dict):
                for v in to.get("value") or []:
                    addr = (v or {}).get("address") or ""
                    if addr:
                        terms.add(addr)
                        terms.add(addr.split("@")[0])
                    for part in re.split(r"[\s,]+", (v or {}).get("name") or ""):
                        if len(part) >= 3:
                            terms.add(part)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(obj)
    return sorted((t for t in terms if len(t) >= 3), key=len, reverse=True)


def _seg_template(seg, prev):
    if not seg:
        return seg
    if prev in ("in", "pub", "profile", "m", "u", "user", "users"):
        return "<TOK>"
    if re.fullmatch(r"\d{5,}", seg):
        return "<ID>"
    if re.fullmatch(r"[A-Za-z][A-Za-z_.-]{0,23}", seg) or re.fullmatch(r"\d{1,4}", seg):
        return seg
    return "<TOK>"


def url_template(u):
    """Structural template of a URL: host + path shape + query parameter names. No values."""
    for _ in range(3):
        u2 = html.unescape(u)
        if u2 == u:
            break
        u = u2
    if not re.match(r"(?i)[a-z]+://", u):
        u = "http://" + u
    try:
        p = urlsplit(u)
        host = (p.hostname or "").lower()
    except ValueError:
        return "<URL>"
    segs = p.path.split("/")
    out, prev = [], ""
    for s in segs:
        out.append(_seg_template(s, prev))
        prev = s.lower()
    path = "/".join(out)
    names = []
    for k, _ in parse_qsl(p.query, keep_blank_values=True):
        k = k if re.fullmatch(r"[A-Za-z0-9_.\-\[\]]{1,32}", k) else "<KEY>"
        if k not in names:
            names.append(k)
    q = ("?" + ",".join(names)) if names else ""
    return f"<URL {host}{path}{q}>"


def sanitize_text(s, terms=(), secrets=None, max_len=MAX_STR):
    if not isinstance(s, str):
        s = str(s)
    secrets = known_secrets() if secrets is None else secrets
    for sec in secrets:
        s = s.replace(sec, "<SECRET>")
    for _ in range(3):
        s2 = html.unescape(s)
        if s2 == s:
            break
        s = s2
    s = ENC_URL_RE.sub(lambda m: url_template(unquote(unquote(m.group(0)))), s)
    s = URL_RE.sub(lambda m: url_template(m.group(0)), s)
    s = JWT_RE.sub("<JWT>", s)
    s = BEARER_RE.sub(lambda m: f"{m.group(1)} <TOK>", s)
    s = KV_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}<REDACTED>", s)
    s = EMAIL_RE.sub("<EMAIL>", s)
    for t in terms:
        s = re.sub(re.escape(t), "<USER>", s, flags=re.I)
    s = LONGTOK_RE.sub(lambda m: "<TOK>" if _is_opaque(m.group(0)) else m.group(0), s)
    if max_len and len(s) > max_len:
        s = s[:max_len] + f"…<+{len(s) - max_len}>"
    return s


def _key_is_sensitive(k):
    kl = str(k).lower()
    return kl in _SENSITIVE_KEY_EXACT or any(p in kl for p in _SENSITIVE_KEY_PARTS)


def sanitize_obj(o, terms=(), secrets=None, max_len=MAX_STR):
    secrets = known_secrets() if secrets is None else secrets
    if isinstance(o, dict):
        r = {}
        for k, v in o.items():
            ks = sanitize_text(str(k), terms, secrets, 64)
            if str(k).lower() in DENY_FIELDS:
                r[ks] = f"<OMITTED {type(v).__name__} len={len(v) if hasattr(v, '__len__') else '?'}>"
            elif _key_is_sensitive(k):
                r[ks] = "<REDACTED>"
            else:
                r[ks] = sanitize_obj(v, terms, secrets, max_len)
        return r
    if isinstance(o, (list, tuple)):
        return [sanitize_obj(v, terms, secrets, max_len) for v in o]
    if isinstance(o, str):
        return sanitize_text(o, terms, secrets, max_len)
    return o


def assert_clean(s, terms=(), secrets=None):
    """Raise SanitizationError if `s` still looks like it contains sensitive data."""
    secrets = known_secrets() if secrets is None else secrets
    probe = PLACEHOLDER_RE.sub(" <P> ", URL_TMPL_RE.sub(" <P> ", s))
    for sec in secrets:
        if sec in s:
            raise SanitizationError("known secret")
    if JWT_RE.search(probe):
        raise SanitizationError("jwt")
    if re.search(r"(?i)(?:https?|ftp)://|www\.[a-z0-9-]+\.[a-z]{2,}|https?%3A%2F%2F", probe):
        raise SanitizationError("raw url")
    if re.search(r"(?i)magic[_-]?link\s*[=:]\s*[\"']?(?!<)\S", s):
        raise SanitizationError("magic link")
    if KV_STRICT_RE.search(probe):
        raise SanitizationError("key=value secret")
    if EMAIL_RE.search(probe):
        raise SanitizationError("email")
    for t in terms:
        if re.search(re.escape(t), probe, flags=re.I):
            raise SanitizationError("identity term")
    for m in LONGTOK_RE.finditer(probe):
        if _is_opaque(m.group(0)):
            raise SanitizationError("opaque token")
    return s


def safe_render(*parts, terms=(), secrets=None, max_len=MAX_STR):
    secrets = known_secrets() if secrets is None else secrets
    out = []
    for p in parts:
        if isinstance(p, (dict, list, tuple)):
            out.append(json.dumps(sanitize_obj(p, terms, secrets, max_len), ensure_ascii=True))
        else:
            out.append(sanitize_text(p, terms, secrets, max_len=0))
    line = " ".join(out)
    return assert_clean(line, terms, secrets)


def safe_print(*parts, terms=(), secrets=None, max_len=MAX_STR, file=None):
    """Print sanitized output, or suppress everything and exit(3) if the check fails."""
    try:
        line = safe_render(*parts, terms=terms, secrets=secrets, max_len=max_len)
    except SanitizationError as e:
        print(f"[output suppressed: sanitization check failed ({e})]", file=sys.stderr)
        sys.exit(3)
    print(line, file=file or sys.stdout)
