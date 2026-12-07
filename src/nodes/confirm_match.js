// n8n Code node "Match Confirmations" (run once for all items) — Job Details Enrichment
// Input: Gmail confirmation e-mails (read-only search). Sheet rows: $('Read Jobs').
// Deterministic, no AI. Per row:
//   RELIABLE  = the row's full normalized title appears in the e-mail AND (a company word of the row appears in
//               the e-mail/sender domain OR the row's reference number appears)  -> submitted + application_date
//   UNCERTAIN = full title (>= 20 chars) without company evidence                -> confirmation_review + note
//   Company alone never changes anything. Existing 'submitted' rows only get an empty application_date filled.
//   A missing confirmation never changes a status. Each e-mail is applied to a row only once (id in notes).

const OPEN = ['', 'needs_review', 'awaiting_approval', 'possible_duplicate', 'confirmation_review', 'preview_sent'];
const str = (v) => (v === null || v === undefined) ? '' : String(v).trim();
const decode = (s) => str(s).replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#39;|&apos;/g, "'")
  .replace(/&nbsp;/g, ' ').replace(/&#(\d+);/g, (_, n) => String.fromCharCode(Number(n)));
const norm = (s) => decode(s).normalize('NFKC').toLowerCase();
const normTitle = (s) => norm(s)
  .replace(/\((?:\s*(?:[mwfdxi]|div|gn|all genders)\s*[\/|,_]?)+\)/g, ' ')
  .replace(/\b[mwfd]_[mwfd]_[mwfd]\b/g, ' ')
  .replace(/\(\s*\d{4,}\s*\)/g, ' ')
  .replace(/[*:_]in\b/g, '')
  .replace(/(\.{2,}|…)\s*$/, '')
  .replace(/[^\p{L}\p{N}]+/gu, ' ').replace(/\s+/g, ' ').trim();
const companyWords = (s) => norm(s).replace(/\([^)]*\)/g, ' ')
  .replace(/\b(gmbh|mbh|ag|se|kg|kgaa|co|ug|ohg|gbr|e\.?\s?v\.?|inc|ltd|llc|gruppe|group|germany|deutschland|und|the)\b/g, ' ')
  .split(/[^\p{L}\p{N}]+/u).filter((w) => w.length > 2);
const GENERIC = /^(werkstudent|working student|praktikant|studentische hilfskraft|minijob)$/;

const mails = $input.all().map((i) => i.json || {}).filter((m) => m.id);
const rows = $('Read Jobs').all().map((i) => i.json || {}).filter((r) => str(r.job_key));
const best = new Map();   // job_key -> { level, mail }

for (const m of mails) {
  const sender = norm(((m.from || {}).value || [{}])[0].address).split('@')[1] || '';
  const body = normTitle(`${str(m.subject)} ${str(m.text).slice(0, 4000)}`);
  const raw = `${norm(m.subject)} ${norm(m.text).slice(0, 4000)} ${sender}`;
  for (const r of rows) {
    const t = normTitle(r.title).replace(/\s+(in\s+)?berlin$/, '');   // "… in Berlin" is often not repeated
    if (t.length < 12 || GENERIC.test(t) || !body.includes(t)) continue;
    const ref = (str(r.title).match(/\((\d{4,})\)/) || [])[1];
    const company = companyWords(r.company).some((w) => raw.includes(w)) || (ref && raw.includes(ref));
    const level = company ? 2 : (t.length >= 20 ? 1 : 0);
    if (!level) continue;
    const prev = best.get(str(r.job_key));
    const date = str(m.date).slice(0, 10);
    if (!prev || level > prev.level || (level === prev.level && date < prev.date)) {
      best.set(str(r.job_key), { level, id: str(m.id), date, sender, subject: str(m.subject).slice(0, 80) });
    }
  }
}

const out = [];
for (const r of rows) {
  const b = best.get(str(r.job_key));
  if (!b || str(r.notes).includes(`confirmation_email_id=${b.id}`)) continue;
  const status = str(r.application_status);
  const note = `confirmation e-mail ${b.date} from ${b.sender} ("${b.subject}") confirmation_email_id=${b.id}`;
  const notes = (extra) => [str(r.notes), extra].filter(Boolean).join(' | ');
  if (status === 'submitted') {
    if (!str(r.application_date) && b.level === 2) out.push({ json: { job_key: r.job_key, application_date: b.date, notes: notes(`application date from ${note}`) } });
  } else if (OPEN.includes(status)) {
    if (b.level === 2) out.push({ json: { job_key: r.job_key, application_status: 'submitted', application_date: b.date, notes: notes(`submitted (confirmed by ${note})`) } });
    else if (status !== 'confirmation_review') out.push({ json: { job_key: r.job_key, application_status: 'confirmation_review',
      notes: notes(`possible application confirmation (title matches, company not confirmed): ${note} -> please check`) } });
  }
}
return out;
