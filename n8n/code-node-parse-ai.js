// n8n Code node: "Parse AI output"
// Mode: Run Once for All Items
//
// Input:  items from the Merge node "Combine file + AI answer"
//         (file_name from the If node + Claude's answer from the Anthropic node)
// Output: the same fields as "Parse invoice XML", with source_branch = 'ai',
//         so both branches can be merged and checked by the same validation step.

// find Claude's text answer, whatever shape the Anthropic node returns
function findText(j) {
  if (!j) return null;
  if (typeof j.text === 'string') return j.text;
  if (Array.isArray(j.content)) {
    const t = j.content.find(c => c && c.type === 'text' && typeof c.text === 'string');
    if (t) return t.text;
  }
  if (typeof j.content === 'string') return j.content;
  if (typeof j.output === 'string') return j.output;
  if (j.message) return findText(j.message);
  // last resort: the first string anywhere that contains a JSON object
  for (const v of Object.values(j)) {
    if (typeof v === 'string' && v.includes('{')) return v;
    if (v && typeof v === 'object') { const t = findText(v); if (t) return t; }
  }
  return null;
}

function toJson(text) {
  const cleaned = text.replace(/```(?:json)?/gi, '').trim();     // remove ```json fences
  const start = cleaned.indexOf('{');
  const end = cleaned.lastIndexOf('}');
  if (start === -1 || end === -1) throw new Error('no JSON object in the AI answer');
  return JSON.parse(cleaned.slice(start, end + 1));
}

const amount = v => (v === null || v === undefined || v === '' ? null : String(v).trim());
const clean = s => (typeof s === 'string' ? s.replace(/\s+/g, ' ').trim() : null) || null;

const out = [];
for (const item of $input.all()) {
  const j = item.json;
  const base = { file_name: j.file_name, source_branch: 'ai', model: j.model ?? null };
  try {
    const text = findText(j);
    if (!text) throw new Error('no text answer from the AI node');
    const d = toJson(text);
    const breakdown = Array.isArray(d.tax_breakdown)
      ? d.tax_breakdown.map(t => ({ rate: t.rate === null ? null : Number(t.rate), category: t.category || 'S' }))
      : [];
    out.push({ json: {
      ...base,
      invoice_number: clean(d.invoice_number),
      type_code: '380',                                  // plain PDFs: treated as normal invoices
      invoice_date: d.invoice_date || null,
      due_date: d.due_date || null,
      supplier_name: clean(d.supplier_name),
      ust_id: clean(d.ust_id),
      tax_number: clean(d.tax_number),
      iban: d.iban ? String(d.iban).replace(/\s+/g, '').toUpperCase() : null,
      currency: d.currency || 'EUR',
      netto: amount(d.netto),
      mwst: amount(d.mwst),
      brutto: amount(d.brutto),
      vat_rates: [...new Set(breakdown.map(t => t.rate).filter(r => r !== null))].sort((a, b) => b - a),
      tax_breakdown: breakdown,
      parse_error: null,
    } });
  } catch (e) {
    out.push({ json: { ...base, parse_error: e.message } });
  }
}
return out;
