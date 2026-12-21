// n8n Code node: "Extract embedded XML"
// Mode: Run Once for All Items
// Needs n8n started with:  NODE_FUNCTION_ALLOW_BUILTIN=zlib npx n8n
//
// Input:  items with a binary property "data" (a PDF)
// Output: one item per file: file_name, has_xml, xml, embedded_files, error

const zlib = require('zlib');

function extractEmbeddedXml(buf) {
  const s = buf.toString('latin1');            // 1 character = 1 byte, safe for searching
  const candidates = [];
  const streamRe = /stream\r?\n/g;
  let m;
  while ((m = streamRe.exec(s)) !== null) {
    const dataStart = m.index + m[0].length;
    const objPos = s.lastIndexOf(' obj', m.index);   // start of this PDF object
    if (objPos === -1) continue;
    const dict = s.slice(objPos, m.index);          // the object's dictionary
    const endPos = s.indexOf('endstream', dataStart);
    if (endPos === -1) break;
    let raw = buf.subarray(dataStart, endPos);
    if (raw[raw.length - 1] === 0x0a) raw = raw.subarray(0, raw.length - 1);  // trailing \n
    if (raw[raw.length - 1] === 0x0d) raw = raw.subarray(0, raw.length - 1);  // trailing \r
    if (/\/Type\s*\/EmbeddedFile/.test(dict)) {
      candidates.push({ raw, flate: /\/FlateDecode/.test(dict) });
    }
    // jump past "endstream", otherwise its "stream" is read as a new stream
    streamRe.lastIndex = endPos + 'endstream'.length;
  }
  for (const c of candidates) {
    let data;
    try {
      data = c.flate ? zlib.inflateSync(c.raw) : c.raw;
    } catch (e) {
      try { data = zlib.inflateRawSync(c.raw); } catch (e2) { continue; }
    }
    const text = data.toString('utf8').replace(/^\uFEFF/, '');
    if (/CrossIndustryInvoice|<Invoice[\s>]|<ubl:Invoice/.test(text)) {
      return { has_xml: true, xml: text, embedded_files: candidates.length };
    }
  }
  return { has_xml: false, xml: null, embedded_files: candidates.length };
}

const items = $input.all();
const out = [];
for (let i = 0; i < items.length; i++) {
  const fileName = items[i].binary?.data?.fileName ?? `item_${i}`;
  try {
    const buf = await this.helpers.getBinaryDataBuffer(i, 'data');
    // keep the original PDF (binary) on the item: the AI branch sends it to Claude
    out.push({ json: { file_name: fileName, ...extractEmbeddedXml(buf), error: null }, binary: items[i].binary });
  } catch (e) {
    // one broken file must not stop the whole run
    out.push({ json: { file_name: fileName, has_xml: false, xml: null, embedded_files: 0, error: e.message }, binary: items[i].binary });
  }
}
return out;
