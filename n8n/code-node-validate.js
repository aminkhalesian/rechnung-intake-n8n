// n8n Code node: "Validate invoices"
// Mode: Run Once for All Items
//
// Reads the parsed invoices from the node "All parsed invoices" (XML + AI) and the rows that
// already exist in Supabase from the node "Get existing invoices".
// Adds two fields to every invoice: is_valid (true/false) and reasons (list).
//
// Rules (decided 21 Dec 2026):
//  1. Netto + MwSt = Brutto (1 cent tolerance for rounding)
//  2. VAT rate is 19 % or 7 %; 0 % only with an exemption category (Z, E, AE, K, G, O)
//  3. IBAN, if present, has a valid checksum
//  4. Required: invoice number, supplier, invoice date, Brutto;
//     USt-IdNr. or Steuernummer unless it is a small invoice (Brutto <= 250 EUR);
//     a USt-IdNr. must look like one (DE + 9 digits; other EU: 2 letters + 2-12 characters)
//     and must not be the IBAN (added 21 Dec 2026 after the AI put an IBAN into ust_id);
//     a German USt-IdNr. must also pass its check digit, ISO 7064 MOD 11,10
//     (added 23 Dec 2026 after a LinkedIn comment: a misread digit keeps the DE + 9 format)
//
// Normalisation (added 23 Dec 2026): a German Steuernummer never starts with letters.
// If the AI put a USt-IdNr. (country code + digits) into tax_number, it is moved to ust_id
// before the checks run, so the USt-IdNr. checks apply to it.
//  5. Not a duplicate: same supplier + invoice number already in the database
//     or earlier in this same batch
//
// Extra flag (added 21 Dec 2026): already_in_review = true when an invoice that
// fails the checks is already waiting in review_queue (status 'open').
// Those are only logged, not added to the review queue a second time.

const PARSE_NODE = 'All parsed invoices';   // Merge node: XML branch + AI branch
const DB_NODE = 'Get existing invoices';
const REVIEW_NODE = 'Get open reviews';
const EXEMPT_CATEGORIES = ['Z', 'E', 'AE', 'K', 'G', 'O'];
const SMALL_INVOICE_LIMIT = 250;

// supplier + invoice number, written the same way every time
function dupKey(supplier, number) {
  const s = (supplier || '').toLowerCase().replace(/\s+/g, ' ').trim();
  const n = (number || '').trim();
  return `${s}|${n}`;
}

// IBAN check (ISO 13616, mod 97)
function ibanIsValid(iban) {
  const s = iban.replace(/\s+/g, '').toUpperCase();
  if (!/^[A-Z]{2}\d{2}[A-Z0-9]{10,30}$/.test(s)) return false;
  const moved = s.slice(4) + s.slice(0, 4);
  const digits = moved.replace(/[A-Z]/g, c => String(c.charCodeAt(0) - 55));
  let rest = 0;
  for (const d of digits) rest = (rest * 10 + Number(d)) % 97;
  return rest === 1;
}

// German USt-IdNr. check digit (ISO 7064 MOD 11,10, as published by the BZSt)
function deUstCheckDigitOk(u) {
  if (!/^DE\d{9}$/.test(u)) return false;
  let product = 10;
  for (const ch of u.slice(2, 10)) {
    let total = (Number(ch) + product) % 10;
    if (total === 0) total = 10;
    product = (2 * total) % 11;
  }
  let check = 11 - product;
  if (check === 10) check = 0;
  return check === Number(u[10]);
}

const cents = v => Math.round(Number(v) * 100);   // compare money in whole cents

// rows already in the database (an empty table gives one empty item)
const seen = new Set(
  $(DB_NODE).all()
    .map(i => i.json)
    .filter(r => r && r.invoice_number)
    .map(r => dupKey(r.supplier_name, r.invoice_number))
);

// open review items: supplier + invoice number -> id of the review row
const openReviews = new Map();
for (const r of $(REVIEW_NODE).all().map(i => i.json)) {
  if (!r || !r.id) continue;
  let data = r.extracted_data;
  if (typeof data === 'string') { try { data = JSON.parse(data); } catch (e) { data = null; } }
  if (data && data.invoice_number && data.supplier_name) {
    openReviews.set(dupKey(data.supplier_name, data.invoice_number), r.id);
  }
}

const out = [];
for (const item of $(PARSE_NODE).all()) {
  const inv = { ...item.json };
  const reasons = [];

  // normalisation: USt-IdNr. found in the Steuernummer field
  if (inv.tax_number && /^[A-Z]{2}/i.test(String(inv.tax_number).trim())) {
    if (!inv.ust_id) {
      inv.ust_id = String(inv.tax_number).replace(/\s+/g, '').toUpperCase();
      inv.tax_number = null;
      inv.ust_id_moved_from_tax_number = true;
    } else {
      reasons.push('invalid_tax_number');
    }
  }

  if (inv.parse_error) {
    reasons.push('parse_error');
  } else {
    // rule 4: required fields
    if (!inv.invoice_number) reasons.push('missing_invoice_number');
    if (!inv.supplier_name) reasons.push('missing_supplier');
    if (!inv.invoice_date) reasons.push('missing_invoice_date');
    if (inv.brutto === null || inv.brutto === undefined || inv.brutto === '') reasons.push('missing_brutto');
    const small = inv.brutto !== null && Math.abs(Number(inv.brutto)) <= SMALL_INVOICE_LIMIT;
    if (!inv.ust_id && !inv.tax_number && !small) reasons.push('missing_ust_id');
    if (inv.ust_id) {
      const u = String(inv.ust_id).replace(/\s+/g, '').toUpperCase();
      const looksRight = u.startsWith('DE') ? /^DE\d{9}$/.test(u) : /^[A-Z]{2}[A-Z0-9]{2,12}$/.test(u);
      const isIban = inv.iban && u === String(inv.iban).replace(/\s+/g, '').toUpperCase();
      if (!looksRight || isIban) reasons.push('invalid_ust_id');
      else if (u.startsWith('DE') && !deUstCheckDigitOk(u)) reasons.push('ust_id_check_digit_failed');
    }

    // rule 1: totals
    if (inv.netto !== null && inv.mwst !== null && inv.brutto !== null) {
      if (Math.abs(cents(inv.netto) + cents(inv.mwst) - cents(inv.brutto)) > 1) {
        reasons.push('netto_plus_mwst_ne_brutto');
      }
    }

    // rule 2: VAT rates
    for (const t of inv.tax_breakdown || []) {
      const okStandard = t.rate === 19 || t.rate === 7;
      const okExempt = t.rate === 0 && EXEMPT_CATEGORIES.includes(t.category);
      if (!okStandard && !okExempt) { reasons.push('vat_rate_not_19_or_7'); break; }
    }

    // rule 3: IBAN
    if (inv.iban && !ibanIsValid(inv.iban)) reasons.push('invalid_iban_checksum');

    // rule 5: duplicates (database + this batch)
    if (inv.invoice_number && inv.supplier_name) {
      const key = dupKey(inv.supplier_name, inv.invoice_number);
      if (seen.has(key)) reasons.push('duplicate_invoice_number');
      seen.add(key);
    }
  }

  const isValid = reasons.length === 0;
  const reviewId = isValid ? null
    : (openReviews.get(dupKey(inv.supplier_name, inv.invoice_number)) ?? null);
  out.push({ json: {
    ...inv,
    is_valid: isValid,
    reasons,
    already_in_review: reviewId !== null,
    existing_review_id: reviewId,
  } });
}
return out;
