// n8n Code node "Clean & Extract Job Alerts" (mode: run once for all items) — v2
// Replaces every URL in the alert text by either a safe marker [JOB_REF_NNN] (vacancy links)
// or nothing (all other links). Only canonical URLs built from verified public job IDs are kept,
// in job_refs[], which is NOT part of `content` and is never sent to the LLM.

const allowedSenders = {
  "jobalerts-noreply@linkedin.com": "LinkedIn",
  "jobs-noreply@linkedin.com": "LinkedIn",
  "donotreply@match.indeed.com": "Indeed",
  "donotreply@jobalert.indeed.com": "Indeed",
  "jobs@mail.xing.com": "XING",
  "info@jobagent.stepstone.de": "Stepstone"
};

const footerPatterns = {
  LinkedIn: /See all jobs on LinkedIn:|This email was intended for|Manage your job alerts:/i,
  Indeed: /Möchten Sie mehr Job-Vorschläge|Geben Sie diese E-Mail nicht weiter|Halten Sie Ihr Indeed-Profil aktuell/i,
  XING: /Show all search results:|What's your current jobseeker status\?|Follow us for tips/i,
  Stepstone: /See all matching jobs|Manage all your subscriptions|Unsubscribe from this email/i
};

const URL_RE = /https?:\/\/[^\s<>"'\])]+/gi;
const NON_JOB_LABEL = /report this job|see all|manage|unsubscribe|subscription|privacy|terms|contact|view message in browser|help|profil/i;

function decodeEntities(s) {
  return String(s || "")
    .replace(/&#(\d+);/g, (_, n) => String.fromCharCode(Number(n)))
    .replace(/&quot;/g, '"').replace(/&#39;/g, "'")
    .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&");
}

function normalize(s) {
  return decodeEntities(s).normalize("NFKC").toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

// Minimal URL parser: the n8n task-runner sandbox has no global URL/URLSearchParams.
function parseUrl(raw) {
  const m = decodeEntities(raw).match(/^https?:\/\/([^\/?#:]+)(?::\d+)?([^?#]*)(\?[^#]*)?/i);
  if (!m) return null;
  const params = {};
  for (const kv of (m[3] || "").slice(1).split("&")) {
    if (!kv) continue;
    const i = kv.indexOf("=");
    const k = i < 0 ? kv : kv.slice(0, i);
    const v = i < 0 ? "" : kv.slice(i + 1);
    try { params[decodeURIComponent(k)] = decodeURIComponent(v.replace(/\+/g, " ")); }
    catch (e) { params[k] = v; }
  }
  return { host: m[1].toLowerCase(), path: m[2] || "/", params };
}

// Returns null for links that do not point to a vacancy, otherwise
// { platform_job_id, job_url } where job_url is set only for verified public IDs.
function classifyUrl(platform, rawUrl, linePrefix, prevLine) {
  const u = parseUrl(rawUrl);
  if (!u) return null;
  const host = u.host;
  const path = u.path;

  if (platform === "LinkedIn") {
    const m = path.match(/\/jobs\/view\/(?:[\w%-]+-)?(\d{6,})\/?$/);
    if (host.endsWith("linkedin.com") && m) {
      return { platform_job_id: m[1], job_url: `https://www.linkedin.com/jobs/view/${m[1]}/` };
    }
    return null;
  }

  if (platform === "Indeed") {
    if (!/(^|\.)indeed\.com$/.test(host) || host.startsWith("cts.")) return null;
    if (!/^\/(rc\/clk|pagead\/clk|viewjob)/.test(path)) return null;
    const jk = u.params.jk;
    if (jk && /^[0-9a-f]{16}$/i.test(jk)) {
      return { platform_job_id: jk.toLowerCase(), job_url: `https://de.indeed.com/viewjob?jk=${jk.toLowerCase()}` };
    }
    return { platform_job_id: null, job_url: null }; // sponsored / tracking-only vacancy link
  }

  if (platform === "XING") {
    if (!host.endsWith("xing.com")) return null;
    const m = path.match(/^\/jobs\/([a-z0-9-]+-(\d{5,}))\/?$/i);
    if (m) return { platform_job_id: m[2], job_url: `https://www.xing.com/jobs/${m[1]}` };
    if (/^\s*=>\s*$/.test(linePrefix)) return { platform_job_id: null, job_url: null };
    return null;
  }

  if (platform === "Stepstone") {
    if (!host.endsWith("stepstone.de")) return null;
    const m = path.match(/^\/stellenangebote--[\w-]+--(\d{5,})-inline\.html$/i);
    if (m) return { platform_job_id: m[1], job_url: `https://www.stepstone.de${path}` };
    if (host.startsWith("click.") && !NON_JOB_LABEL.test(prevLine) && !NON_JOB_LABEL.test(linePrefix)) {
      return { platform_job_id: null, job_url: null };
    }
    return null;
  }
  return null;
}

function buildContent(platform, rawText) {
  let text = rawText.split(footerPatterns[platform])[0];
  const refs = [];
  const byId = {};
  let lastMarkerEnd = 0;
  let out = "";
  let cursor = 0;

  for (const m of text.matchAll(URL_RE)) {
    const start = m.index;
    const lineStart = text.lastIndexOf("\n", start - 1) + 1;
    const linePrefix = text.slice(lineStart, start);
    const before = text.slice(0, lineStart).split("\n").map(l => l.trim()).filter(Boolean);
    const prevLine = linePrefix.trim() ? "" : (before[before.length - 1] || "");
    const cls = classifyUrl(platform, m[0], linePrefix, prevLine);

    out += text.slice(cursor, start);
    cursor = start + m[0].length;
    if (!cls) continue;

    let ref = cls.platform_job_id ? byId[cls.platform_job_id] : null;
    if (!ref) {
      ref = {
        ref: `JOB_REF_${String(refs.length + 1).padStart(3, "0")}`,
        platform_job_id: cls.platform_job_id,
        job_url: cls.job_url,
        url_status: cls.job_url ? "verified_id" : "no_public_url",
        // normalized text between the previous marker and this one (used to validate the LLM's ref)
        // URLs are removed BEFORE normalizing so no tracking-token fragments end up in the window
        context: text.slice(lastMarkerEnd, start).replace(URL_RE, " ")
          .split("\n").map(normalize).filter(Boolean).join("\n").slice(-800)
      };
      refs.push(ref);
      if (cls.platform_job_id) byId[cls.platform_job_id] = ref;
    }
    out += ` [${ref.ref}] `;
    lastMarkerEnd = cursor;
  }
  out += text.slice(cursor);

  // Short window after each marker (some layouts put company/location after the link).
  const markerPos = [];
  for (const m of out.matchAll(/\[(JOB_REF_\d{3})\]/g)) markerPos.push({ ref: m[1], end: m.index + m[0].length, start: m.index });
  for (let i = 0; i < markerPos.length; i++) {
    const r = refs.find(x => x.ref === markerPos[i].ref);
    if (!r || r.context_after !== undefined) continue;
    const stop = i + 1 < markerPos.length ? markerPos[i + 1].start : out.length;
    r.context_after = out.slice(markerPos[i].end, stop).split("\n").map(normalize).filter(Boolean).slice(0, 3).join("\n");
  }

  const content = decodeEntities(out)
    .replace(/https?:\/\/\S+/g, "")              // defensive: no URL may survive
    .replace(/[͏​-‏﻿]/g, "")
    .replace(/[ \t]+/g, " ")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
  return { content, refs };
}

const results = [];
for (const item of $input.all()) {
  const email = item.json;
  const sender = (email.from?.value?.[0]?.address || "").toLowerCase();
  const platform = allowedSenders[sender];
  if (!platform) continue;

  const rawText = email.text || "";
  const html = email.html || "";
  const { content, refs } = buildContent(platform, rawText);

  results.push({
    json: {
      email_id: email.id,
      platform,
      source: sender,
      subject: email.subject || "",
      date: email.date || "",
      content,
      job_refs: refs,
      job_ref_count: refs.length,
      public_url_count: refs.filter(r => r.job_url).length,
      gmail_url: `https://mail.google.com/mail/u/0/#all/${email.id}`,
      original_characters: html.length,
      cleaned_characters: content.length
    }
  });
}

return results;
