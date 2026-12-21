// n8n Code node: "Parse invoice XML"
// Mode: Run Once for All Items
//
// Input:  items from "Extract embedded XML" (file_name, has_xml, xml)
// Output: one item per file with the fields of the `invoices` table,
//         plus type_code and parse_error. Values are read exactly as written
//         in the XML; checking them is the job of the validation step.
//
// Format: ZUGFeRD 2.x / Factur-X / XRechnung in CII syntax (CrossIndustryInvoice).

// ---- small helpers (work with any namespace prefix: ram:, rsm:, or none)
const tag = name => `(?:[A-Za-z0-9_]+:)?${name}`;

function block(xml, name) {                    // inner XML of the first <name>...</name>
  const re = new RegExp(`<${tag(name)}(?:\\s[^>]*)?>([\\s\\S]*?)</${tag(name)}>`);
  const m = xml && xml.match(re);
  return m ? m[1] : null;
}
function blocks(xml, name) {                   // inner XML of every <name>...</name>
  const re = new RegExp(`<${tag(name)}(?:\\s[^>]*)?>([\\s\\S]*?)</${tag(name)}>`, 'g');
  return xml ? [...xml.matchAll(re)].map(m => m[1]) : [];
}
function decode(s) {
  return s.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"')
          .replace(/&apos;/g, "'").replace(/&amp;/g, '&').trim();
}
function text(xml, name, attrFilter) {         // text of the first <name> (optionally with an attribute)
  if (!xml) return null;
  const attr = attrFilter ? `\\s[^>]*${attrFilter}[^>]*` : '(?:\\s[^>]*)?';
  const re = new RegExp(`<${tag(name)}${attr}>([^<]*)</${tag(name)}>`);
  const m = xml.match(re);
  return m ? decode(m[1]) : null;
}
function isoDate(s) {                          // CII format 102 = YYYYMMDD
  return s && /^\d{8}$/.test(s) ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}` : null;
}

function parseCii(xml) {
  if (!/CrossIndustryInvoice/.test(xml)) throw new Error('not a CII (CrossIndustryInvoice) document');

  const doc = block(xml, 'ExchangedDocument');
  const seller = block(xml, 'SellerTradeParty');
  const settlement = block(xml, 'ApplicableHeaderTradeSettlement');
  const totals = block(settlement, 'SpecifiedTradeSettlementHeaderMonetarySummation');
  const currency = text(settlement, 'InvoiceCurrencyCode') || 'EUR';

  // TaxTotalAmount can appear twice (invoice currency and accounting currency)
  const taxTotal = text(totals, 'TaxTotalAmount', `currencyID="${currency}"`)
                ?? text(totals, 'TaxTotalAmount');

  // one entry per VAT group on the invoice: rate + category
  // categories: S standard, Z zero rated, E exempt, AE reverse charge, K intra-EU, G export, O outside scope
  const taxBreakdown = blocks(settlement, 'ApplicableTradeTax').map(t => ({
    rate: text(t, 'RateApplicablePercent') === null ? null : Number(text(t, 'RateApplicablePercent')),
    category: text(t, 'CategoryCode'),
  }));
  const rates = taxBreakdown.map(t => t.rate).filter(r => r !== null);

  const iban = text(block(settlement, 'PayeePartyCreditorFinancialAccount'), 'IBANID');

  return {
    invoice_number: text(doc, 'ID'),
    type_code: text(doc, 'TypeCode'),            // 380 invoice, 381 credit note, 384 correction ...
    invoice_date: isoDate(text(block(doc, 'IssueDateTime'), 'DateTimeString')),
    due_date: isoDate(text(block(block(settlement, 'SpecifiedTradePaymentTerms'), 'DueDateDateTime'), 'DateTimeString')),
    // collapse line breaks and double spaces, so the same supplier is always written the same way
    supplier_name: (text(seller, 'Name') || '').replace(/\s+/g, ' ').trim() || null,
    ust_id: text(seller, 'ID', 'schemeID="VA"'),      // USt-IdNr.
    tax_number: text(seller, 'ID', 'schemeID="FC"'),  // Steuernummer (allowed instead of USt-IdNr.)
    iban: iban ? iban.replace(/\s+/g, '').toUpperCase() : null,   // "DE12 1234 ..." -> "DE121234..."
    currency,
    netto: text(totals, 'TaxBasisTotalAmount'),
    mwst: taxTotal,
    brutto: text(totals, 'GrandTotalAmount'),
    vat_rates: [...new Set(rates)].sort((a, b) => b - a),
    tax_breakdown: taxBreakdown,
  };
}

const out = [];
for (const item of $input.all()) {
  const j = item.json;
  const base = { file_name: j.file_name, source_branch: 'xml' };
  try {
    if (!j.xml) throw new Error('no XML on this item');
    out.push({ json: { ...base, ...parseCii(j.xml), parse_error: null } });
  } catch (e) {
    out.push({ json: { ...base, parse_error: e.message } });
  }
}
return out;
