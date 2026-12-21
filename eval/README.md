# Evaluation of the AI branch

`ai_extracted.json` is what the LLM read from the 20 plain PDFs (group B). It was exported from Supabase with this query:

```sql
select json_agg(t) from (
  select file_name, invoice_number, invoice_date::text as invoice_date,
         due_date::text as due_date, supplier_name, ust_id, iban,
         netto::text as netto, mwst::text as mwst, brutto::text as brutto
  from invoices where source_branch = 'ai'
  union all
  select file_name,
         extracted_data->>'invoice_number', extracted_data->>'invoice_date',
         extracted_data->>'due_date', extracted_data->>'supplier_name',
         extracted_data->>'ust_id', extracted_data->>'iban',
         extracted_data->>'netto', extracted_data->>'mwst', extracted_data->>'brutto'
  from review_queue where source_branch = 'ai'
) t;
```

Score it against the ground truth:

```
node eval/evaluate_ai.js eval/ai_extracted.json test-data/ground_truth_synthetic.json
```

To compare another model (e.g. Mistral), swap the LLM node, reset the tables, run the workflow, export again and re-run the script.
