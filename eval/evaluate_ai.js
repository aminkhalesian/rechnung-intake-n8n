// Compares what the AI branch read from the 20 plain PDFs with the ground truth.
// Usage: node eval/evaluate_ai.js eval/ai_extracted.json test-data/ground_truth_synthetic.json
// ai_extracted.json is the output of the SQL query in eval/README.md.
const fs = require('fs');
const [aiPath, gtPath] = process.argv.slice(2);
const ai = JSON.parse(fs.readFileSync(aiPath, 'utf8'));
const gt = Object.fromEntries(JSON.parse(fs.readFileSync(gtPath, 'utf8')).map(g => [g.file, g]));
const fields = ['invoice_number', 'invoice_date', 'due_date', 'supplier_name', 'ust_id', 'iban', 'netto', 'mwst', 'brutto'];
const norm = (k, v) => v == null ? null
  : ['netto', 'mwst', 'brutto'].includes(k) ? Number(v).toFixed(2)
  : String(v).replace(/\s+/g, '').toUpperCase();
const score = { clean: [0, 0], scan: [0, 0] };
const perField = Object.fromEntries(fields.map(f => [f, { clean: [0, 0], scan: [0, 0] }]));
const errors = [];
for (const a of ai) {
  const g = gt[a.file_name];
  const kind = a.file_name.includes('_scan') ? 'scan' : 'clean';
  for (const f of fields) {
    const ok = norm(f, a[f]) === norm(f, g[f]);
    perField[f][kind][1]++; score[kind][1]++;
    if (ok) { perField[f][kind][0]++; score[kind][0]++; }
    else errors.push(`${a.file_name} ${f}: read "${a[f]}", truth "${g[f]}"`);
  }
}
const pct = ([a, b]) => `${a}/${b} (${b ? Math.round((100 * a) / b) : 0}%)`;
console.log('field'.padEnd(16), 'clean PDFs'.padEnd(16), 'scans');
for (const f of fields) console.log(f.padEnd(16), pct(perField[f].clean).padEnd(16), pct(perField[f].scan));
console.log('ALL FIELDS'.padEnd(16), pct(score.clean).padEnd(16), pct(score.scan));
console.log('\nMisreads:\n' + errors.join('\n'));
