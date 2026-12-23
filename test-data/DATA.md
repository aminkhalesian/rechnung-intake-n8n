# Test data for rechnung-intake-mistral-n8n

66 German invoices in three groups. Ground truth is stored next to each group as JSON.

| Group | Count | What it is | Embedded XML | Ground truth |
|---|---|---|---|---|
| `A_zugferd_synthetic` | 20 | Synthetic ZUGFeRD / Factur-X (EN 16931) invoices | Yes. The XML is schema-checked when generated | `ground_truth_synthetic.json` |
| `B_plain_pdf_synthetic` | 20 | Synthetic plain PDFs (6 made to look scanned: `_scan`) | No | `ground_truth_synthetic.json` |
| `C_official_zugferd_corpus` | 26 | Official EN 16931 / XRechnung samples from [ZUGFeRD/corpus](https://github.com/ZUGFeRD/corpus) (`XML-Rechnung/FX`), Apache-2.0 | Yes (also extracted to `xml/`) | `ground_truth_corpus.json` |

All companies, addresses, tax IDs and IBANs in groups A and B are fictional. Group C contains no real personal data.

## How the pipeline should route them
- **A and C:** read the embedded XML directly. No AI call is needed.
- **B:** there is no XML, so these go through Mistral OCR and Mistral structured extraction.

## Ground-truth fields
`invoice_number, invoice_date, due_date, supplier_name, buyer_name, ust_id, iban, currency, netto, mwst, brutto, mwst_rates`, plus `expected_validation` (`pass`/`fail`) and `expected_reasons`.

Ground truth records the values **as printed on the invoice**, including the deliberate errors. That gives two separate scores:
1. **Extraction accuracy:** did the model read what is on the page?
2. **Validation accuracy:** did the rules catch what is wrong?

## Deliberate errors (A + B)
| Reason code | Count | Rule |
|---|---|---|
| `duplicate_invoice_number` | 4 (A19, A20, and 2 in B) | same supplier + invoice number already seen |
| `netto_plus_mwst_ne_brutto` | 3 | Netto + MwSt ≠ Brutto (off by 0.90 € to 100 €) |
| `invalid_iban_checksum` | 2 | IBAN with one wrong digit |
| `vat_rate_not_19_or_7` | 2 | 16 % MwSt (old temporary rate) |
| `missing_ust_id` | 2 | no USt-IdNr. in the footer |

Across groups A and B, 27 invoices should pass and 13 should fail (A: 18 pass, 2 fail; B: 9 pass, 11 fail).

## Edge cases in group C (worth reading before writing rules)
- Credit notes (`Gutschrift`) and invoice corrections with **negative amounts**.
- **0 % VAT** cases: insurance (Versicherungssteuer) and intra-EU deliveries (`Innergemeinschaftliche_Lieferungen`). A strict "only 19 % or 7 %" rule wrongly flags these, so the rule needs a VAT-category exception.
- **Mixed 19 % + 7 %** on one invoice.
- IBANs with spaces (e.g. `DE12 1234 5678 9012 3456 78`), which need to be normalised before the checksum.
- Sample sets reuse invoice numbers: `Lieferant GmbH / 471102` appears 9 times. Run group C as a separate batch, or the duplicate check will flag them.

## Scripts
- `scripts/gen_invoices.py`: regenerates groups A and B (seeded, so the output is reproducible).
- `scripts/extract_xml.py`: pulls the embedded XML and key fields out of ZUGFeRD PDFs.
- `scripts/check.py`: re-checks that the XML matches the ground truth and that the expected validation reasons are consistent.


**Update 23 Dec 2026:** the synthetic USt-IdNr. now carry a valid check digit (ISO 7064 MOD 11,10). Only the last digit of each USt-IdNr. changed; everything else is identical to the first version (same seed). The official corpus samples are unchanged; 18 of them use placeholder USt-IdNr. that fail the check.
