# rechnung-intake-n8n

**German invoice (*Rechnung*) intake pipeline: n8n + Supabase (PostgreSQL, Frankfurt) + an LLM for plain PDFs**

An n8n workflow that takes PDF invoices, reads the data from the embedded e-invoice XML where there is one and with an LLM where there isn't, checks every invoice with deterministic rules, and writes only clean records to PostgreSQL. Everything else goes to a human review queue. Each problem shows up in that queue only once, however often the invoice is sent again.

Tested end to end on 66 invoices: 46 with embedded XML and 20 plain PDFs, 6 of them scans.

## Why two branches
Since 1 January 2025, every German business must be able to receive structured e-invoices (XRechnung / ZUGFeRD). Issuing them becomes mandatory in 2027–2028. Until then, and for exceptions such as small invoices up to €250 and invoices from foreign suppliers, plain PDF invoices keep arriving. So the pipeline reads structured data where it exists, for free and with no mistakes, and spends AI only where it is missing.

## Workflow

```mermaid
flowchart LR
  A[PDF files] --> B[Extract embedded XML<br/>Code node]
  B -->|has XML| C[Parse XML<br/>Code node]
  B -->|no XML| D[Read PDF with LLM<br/>Anthropic node]
  D --> E[Parse AI answer<br/>Code node]
  C --> F[All parsed invoices<br/>Merge]
  E --> F
  F --> G[Look up existing invoices<br/>+ open reviews]
  G --> H[Validate<br/>5 rules]
  H -->|valid| I[(invoices)]
  H -->|invalid, new| J[(review_queue)]
  H -->|invalid, already in review| K[log only]
  I --> L[(run_log)]
  J --> L
  K --> L
```

| Step | How |
|---|---|
| Extract embedded XML | A Code node finds the ZUGFeRD / Factur-X attachment inside the PDF and decompresses it (zlib). No library and no AI. |
| Parse XML | Reads the EN 16931 CII fields: number, dates, seller, USt-IdNr., Steuernummer, IBAN, totals, and VAT rates with their category. |
| Read PDF with LLM | Plain PDFs go to an LLM with a fixed JSON prompt. The prompt says to copy values exactly as printed and never correct them, because correcting is the validator's job. |
| Validate | The same deterministic rules run on both branches (see below). |
| Route | Valid → `invoices`. Invalid → `review_queue`, unless the same supplier + number is already waiting there, in which case it is only logged. Every invoice gets a `run_log` row linked to where it ended up. |

## Validation rules
1. **Totals:** Netto + MwSt = Brutto (1 cent tolerance).
2. **VAT rate:** 19 % or 7 %. 0 % only with an exemption category (E, Z, AE, K, G, O), e.g. insurance or intra-EU supply.
3. **IBAN:** if present, the ISO 13616 mod-97 checksum must be valid.
4. **Required fields:** invoice number, supplier, date and Brutto. USt-IdNr. or Steuernummer is required unless it is a small invoice (≤ €250, *Kleinbetragsrechnung*). A USt-IdNr. must have a valid format, must not be the IBAN, and a German one must pass its check digit (ISO 7064 MOD 11,10). Before the checks, a USt-IdNr. that landed in the Steuernummer field is moved to the right field (a German Steuernummer never starts with letters).
5. **Duplicates:** the same supplier + invoice number already in the database or earlier in the same batch. Supplier names are normalised, so spacing and case don't matter.

## Data model
Three tables in Supabase (`sql/schema.sql`): `invoices`, `review_queue` and `run_log`, linked by nullable foreign keys as an audit trail. Money is `numeric(12,2)`, never float. `unique(supplier_name, invoice_number)` makes the database refuse duplicates even if the workflow gets it wrong. Allowed values for `status`, `result` and `source_branch` are enforced by check constraints.

## Results

**XML branch (46 invoices: 20 synthetic + 26 official EN 16931 / XRechnung samples)**
- Embedded XML found in 46 of 46 ZUGFeRD PDFs, and correctly not found in the 20 plain PDFs.
- 434 of 434 field values matched the reference XML.

**AI branch (20 plain PDFs, model: Claude Haiku 4.5, run of 23 Dec 2026)**

| | Clean PDFs (14) | Scans (6) |
|---|---|---|
| All fields | **126/126 (100 %)** | **45/54 (83 %)** |
| Number, dates, supplier, MwSt, Brutto | 100 % | 100 % |
| Netto | 100 % | 5/6 |
| IBAN | 100 % | 2/6 |
| USt-IdNr. | 100 % | 2/6 |

**End to end (66 invoices, 3 consecutive runs)**
- 11 of 11 deliberately broken plain-PDF invoices were caught (wrong total, invalid IBAN, 16 % VAT, missing USt-IdNr., duplicates), and 9 of 9 clean ones were stored.
- 8 of the AI's 9 scan misreads were stopped by the checks. The 9th was a correct USt-IdNr. that the AI put into the Steuernummer field, so that invoice was stored with the number in the wrong column. The normalisation step now moves it; re-validating the same AI output stores that invoice with the USt-IdNr. in the right field and changes nothing else.
- One misread was exactly the case a format check cannot see: a USt-IdNr. with the right length but shuffled digits (`DE823344532` instead of `DE582334532`). The check digit caught it.
- One full run: 31 stored, 35 to review, 66 log rows. Only 4 of the 26 official samples pass, because 18 of them use placeholder USt-IdNr. such as `DE123456789` (see below).
- Three consecutive runs (XML branch, measured before the check-digit rule): run 2 catches every re-sent invoice as a duplicate, and from run 3 on nothing new is added to the review queue (28 → 28 stored, 18 → 38 → 38 in review).

Field scores: `node eval/evaluate_ai.js eval/ai_extracted.json test-data/ground_truth_synthetic.json`.

## What the testing changed
- **A regression test caught a real bug.** The XML extractor first skipped every second PDF stream. A separate debug workflow checks all 66 files against the expected result, and putting the bug back makes it fail on all 46 ZUGFeRD files.
- **Real data broke assumptions.** One official sample had a line break inside the supplier name, so names are now normalised before the duplicate check. Some official samples use placeholder IBANs with invalid checksums. The XRechnung samples are the same invoices as the EN 16931 ones in another format, and the duplicate check catches them.
- **The schema grew during the build.** `tax_number` and `type_code` were added once the real XML showed they matter. A `manual` source and a `skipped` log result were added once the review flow was clear.
- **The review queue got a second duplicate check.** Re-running the workflow showed that a rejected invoice was added to the queue again each time, so open review items are now checked too.
- **A reader's comment added a rule, and the rule found problems in my own test data.** After the LinkedIn post, a reader pointed out that a USt-IdNr. with one misread digit still looks like DE + 9 digits. A German USt-IdNr. has a check digit, so that rule was added. Running it first showed that 28 of my 38 synthetic USt-IdNr. were random digits that would fail, so the generator now writes a real check digit (only that digit changed; all other data is identical). It also flags 18 of the 26 official samples, which use placeholder numbers. Re-running the scans with the rule in place, the AI produced exactly the misread the reader described, and the check digit caught it.
- **The prompt alone was not enough.** On a scan with no USt-IdNr., the LLM put the IBAN into the USt-IdNr. field. After the prompt was changed to forbid this, it still did it on another scan. A deterministic format check now catches it from any model.

## Data protection design
- Supabase project in the **EU (Frankfurt)** region. Test data is synthetic, or official samples that contain no personal data.
- The XML branch sends nothing to any AI service.
- The LLM is a single swappable node. This build used Claude (Anthropic) on synthetic data. For real invoices, an EU-hosted model such as Mistral would be the natural choice, and the same 20-PDF evaluation can be re-run to compare it.
- *This is a privacy-conscious design, not a legal GDPR certification.*

## Repository
```
n8n/workflow.json            exported n8n workflow
n8n/*.js                     the Code-node sources
n8n/prompt-claude-invoice.txt
sql/schema.sql               Supabase tables
test-data/                   66 invoices + ground truth (see test-data/DATA.md)
eval/                        AI extraction results + scoring script
```

## Run it
1. Create a Supabase project and run `sql/schema.sql`.
2. Start n8n so the Code node may use zlib: `NODE_FUNCTION_ALLOW_BUILTIN=zlib n8n`.
3. Copy the test PDFs into `~/.n8n-files/` (the folder n8n may read from).
4. Import `n8n/workflow.json`, connect Supabase (service role / secret key) and Anthropic credentials, and execute.

## Limitations
- Synthetic invoices use 3 layouts. Real-world layouts are more varied.
- On low-quality scans, long numbers (IBAN, USt-IdNr.) are the weak spot. They are caught, but they still need a human.
- The review queue has no reviewer UI yet: approving or rejecting is done in Supabase directly.
- Duplicate detection is keyed on supplier name + invoice number. Using the USt-IdNr. as the key where present would be more robust.

## Disclaimer
Portfolio project built with AI-assisted development. The architecture, validation rules, test design and debugging were directed and verified by me. Code was written with AI assistance. No real company or customer data is used.
