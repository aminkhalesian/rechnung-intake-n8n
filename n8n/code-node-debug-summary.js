// n8n Code node: "Debug summary"
// Mode: Run Once for All Items
// Compares what the extractor found with what we expect for the test set:
//   A..., EN16931_..., XRECHNUNG_...  -> must contain XML
//   B...                              -> must NOT contain XML (plain PDF)

const items = $input.all().map(it => it.json);

function expected(fileName) {
  if (/^B\d\d_/.test(fileName)) return false;
  if (/^A\d\d_/.test(fileName) || /^(EN16931|XRECHNUNG)_/.test(fileName)) return true;
  return null; // unknown file: no expectation
}

const mismatches = [];
const errors = [];
let withXml = 0, withoutXml = 0;

for (const it of items) {
  if (it.has_xml) withXml++; else withoutXml++;
  if (it.error) errors.push({ file: it.file_name, error: it.error });
  const exp = expected(it.file_name);
  if (exp !== null && exp !== it.has_xml) {
    mismatches.push({ file: it.file_name, expected_xml: exp, found_xml: it.has_xml, embedded_files: it.embedded_files });
  }
}

return [{
  json: {
    total_files: items.length,
    with_xml: withXml,
    without_xml: withoutXml,
    mismatches_count: mismatches.length,
    errors_count: errors.length,
    verdict: mismatches.length === 0 && errors.length === 0 ? 'PASS' : 'FAIL',
    mismatches,
    errors,
  },
}];
