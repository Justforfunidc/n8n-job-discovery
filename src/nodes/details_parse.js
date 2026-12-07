// n8n Code node "Parse Page" (run once for each item) — Job Details Enrichment
// Two separate results (Session 4.6):
//   check_status  = what the PAGE showed: description_public | expired (explicit closed notice) |
//                   removed (HTTP 404/410) | access_restricted | rate_limited | unreachable | unknown_layout
//   availability  = what that means for APPLYING: open_indicated (apply button shown, no closed notice;
//                   an indication, not a guarantee) | closed_confirmed (explicit closed notice) | unknown
// Blocked or unclear pages are never treated as expired. For URL backfills the page title/company must
// match the sheet row (url_verified) before the URL may be saved.

const src = $('Select For Check').item.json;
const r = $json || {};
const status = Number(r.statusCode) || 0;
const body = typeof r.data === 'string' ? r.data : (typeof r.body === 'string' ? r.body : '');

const decode = (s) => String(s || '')
  .replace(/&#(\d+);/g, (_, n) => String.fromCharCode(Number(n)))
  .replace(/&#x([0-9a-f]+);/gi, (_, n) => String.fromCharCode(parseInt(n, 16)))
  .replace(/&quot;/g, '"').replace(/&#39;|&apos;/g, "'").replace(/&nbsp;/g, ' ')
  .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
const text = (h) => decode(String(h || '')
  .replace(/<(br|\/p|\/li|\/h\d|\/div)[^>]*>/gi, '\n').replace(/<li[^>]*>/gi, '- ').replace(/<[^>]+>/g, ' '))
  .replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n').trim();
const all = (re) => [...body.matchAll(re)].map((m) => text(m[1])).filter(Boolean);
const norm = (s) => String(s || '').normalize('NFKC').toLowerCase()
  .replace(/\((?:\s*(?:[mwfdxi]|div|gn|all genders)\s*[\/|,]?)+\)/g, ' ').replace(/[*:_]in\b/g, '')
  .replace(/[^\p{L}\p{N}]+/gu, ' ').replace(/\s+/g, ' ').trim();

let check, description = '', meta = {}, applyShown = false, pageTitle = '';
const CLOSED = /No longer accepting applications|Bewerbungen werden nicht mehr angenommen|Diese Stellenanzeige ist (nicht mehr verfügbar|abgelaufen)|This job has expired/i;
const BLOCKED = /captcha|cf-chl|Authenticating\.\.\.|authwall|security check|Sicherheitsüberprüfung/i;

if (r.error || !status) check = 'unreachable';
else if (status === 429) check = 'rate_limited';
else if ([401, 403, 999].includes(status)) check = 'access_restricted';
else if ([404, 410].includes(status)) check = 'removed';
else if (status !== 200) check = 'unreachable';
else {
  pageTitle = text((body.match(/<title>([\s\S]*?)<\/title>/i) || [])[1] || '');
  if (src.platform === 'LinkedIn') {
    const m = body.match(/class="show-more-less-html__markup[^"]*"[^>]*>([\s\S]*?)<\/div>/);
    description = m ? text(m[1]) : '';
    const bullets = all(/class="[^"]*topcard__flavor--bullet[^"]*"[^>]*>([\s\S]*?)</g);
    const crit = all(/class="[^"]*description__job-criteria-subheader[^"]*"[^>]*>([\s\S]*?)</g);
    const vals = all(/class="[^"]*description__job-criteria-text[^"]*"[^>]*>([\s\S]*?)</g);
    meta = { location: bullets[0] || null, posted: all(/class="[^"]*posted-time-ago__text[^"]*"[^>]*>([\s\S]*?)</g)[0] || null,
             criteria: Object.fromEntries(crit.map((c, i) => [c, vals[i] || ''])) };
    const apply = body.match(/public_jobs_apply-link-(offsite|onsite)|apply-button__(offsite)?/i);
    applyShown = Boolean(apply);
    meta.apply_channel = !apply ? null
      : (/offsite/i.test(apply[0]) ? 'Firmenwebsite (über LinkedIn verlinkt)' : 'LinkedIn');
  } else {
    const m = body.match(/id="jobDescriptionText"[^>]*>([\s\S]*?)<\/div>\s*<\/div>/);
    description = m ? text(m[1]) : '';
    applyShown = /indeed-apply|applyButton|jobsearch-IndeedApplyButton/i.test(body);
  }
  if (CLOSED.test(body)) check = 'expired';
  else if (description.length >= 200) check = 'description_public';
  else if (BLOCKED.test(body)) check = 'access_restricted';
  else check = 'unknown_layout';
}

const availability = check === 'expired' ? 'closed_confirmed'
  : (check === 'description_public' && applyShown ? 'open_indicated' : 'unknown');

// Application e-mail: only an address printed verbatim in the public description, next to an
// application keyword, and only if exactly one such address exists (never guessed, never LLM output).
const EMAIL_RE = /[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}/g;
const APPLY_CTX = /bewerb|application|apply|karriere|career|recruit|personal|jobs?\b|hr\b/i;
const candidates = new Set();
// Addresses given for technical help, upload problems, support, privacy or general questions are not
// application channels (e.g. "Sollten Sie Schwierigkeiten mit dem Upload haben, wenden Sie sich an bewerbung@…").
const NOT_APPLY_CTX = /schwierigkeit|problem|technisch|upload|hochladen|support|hilfe|helpdesk|fragen|frage zu|rückfragen|r(ü|ue)ckfrage|questions?|assistance|trouble|datenschutz|privacy|impressum/i;
for (const m of description.matchAll(EMAIL_RE)) {
  const ctx = description.slice(Math.max(0, m.index - 80), m.index + m[0].length + 20);
  const sentence = description.slice(Math.max(0, description.lastIndexOf('.', m.index - 1) + 1, m.index - 200), m.index + m[0].length);
  if (/no-?reply|datenschutz|privacy|dsb@|abuse@|support@|help(desk)?@|it-?service@|webmaster@/i.test(m[0])) continue;
  if (NOT_APPLY_CTX.test(sentence)) continue;
  if (APPLY_CTX.test(ctx) || APPLY_CTX.test(m[0].split('@')[0])) candidates.add(m[0].toLowerCase());
}
const applicationEmail = candidates.size === 1 ? [...candidates][0] : null;

// URL backfill: page must show the row's title (first 25 normalized chars) and company.
const nt = norm(src.title).slice(0, 25), nc = norm(src.company).split(' ').slice(0, 2).join(' ');
const pt = norm(pageTitle);
const urlVerified = Boolean(pageTitle && nt && nc && pt.includes(nt) && pt.includes(nc));

return { json: {
  ...src, check_status: check, availability, http_status: status || null,
  description_text: description.slice(0, 8000), has_description: check === 'description_public',
  page_meta: meta, url_verified: urlVerified, application_email: applicationEmail,
  application_email_candidates: candidates.size,
  prompt_input: check === 'description_public'
    ? `Titel: ${src.title}\nUnternehmen: ${src.company}\nOrt (Seite): ${meta.location || 'unbekannt'}\n` +
      `Kriterien: ${JSON.stringify(meta.criteria || {})}\n\nStellenbeschreibung:\n${description.slice(0, 8000)}`
    : '',
} };
