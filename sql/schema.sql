-- rechnung-intake-n8n: database schema (Supabase / PostgreSQL)
-- Final state after all changes made during the build (Dec 2026).
-- Run once in the Supabase SQL Editor. Project region: Central EU (Frankfurt).

-- 1) Human review queue (created before invoices because invoices points to it)
create table review_queue (
  id              bigint generated always as identity primary key,
  file_name       text not null,
  source_branch   text check (source_branch in ('xml','ai','manual')),
  extracted_data  jsonb,                 -- everything that was read from the invoice
  reasons         text[] not null,       -- why it failed the checks
  status          text not null default 'open'
                  check (status in ('open','approved','rejected')),
  reviewer_note   text,
  created_at      timestamptz not null default now(),
  reviewed_at     timestamptz
);

-- 2) Validated invoices
create table invoices (
  id              bigint generated always as identity primary key,
  invoice_number  text not null,         -- text: numbers contain letters, slashes, leading zeros
  supplier_name   text not null,
  ust_id          text,                  -- nullable: small invoices (<= 250 EUR) need no tax ID
  tax_number      text,                  -- Steuernummer, legal alternative to USt-IdNr. (added during build)
  type_code       text,                  -- 380 invoice, 381 credit note, 384 correction ... (added during build)
  iban            text,
  invoice_date    date,
  due_date        date,
  currency        text not null default 'EUR',
  netto           numeric(12,2) not null, -- numeric, never float, for money
  mwst            numeric(12,2) not null,
  brutto          numeric(12,2) not null,
  vat_rates       numeric(5,2)[],
  source_branch   text not null check (source_branch in ('xml','ai','manual')),
  file_name       text,
  review_id       bigint references review_queue(id) on delete set null,  -- set when a human approved it
  created_at      timestamptz not null default now(),
  unique (supplier_name, invoice_number)  -- the database itself refuses duplicates
);

-- 3) Run log: one row per invoice per run
create table run_log (
  id              bigint generated always as identity primary key,
  file_name       text not null,
  source_branch   text check (source_branch in ('xml','ai','manual')),
  model           text,
  result          text not null check (result in ('stored','review','skipped','error')),
  reasons         text[],
  duration_ms     integer,
  error_message   text,
  invoice_id      bigint references invoices(id) on delete set null,
  review_id       bigint references review_queue(id) on delete set null,
  created_at      timestamptz not null default now()
);

-- Reset all test data (keeps the tables):
-- truncate table run_log, invoices, review_queue restart identity;
