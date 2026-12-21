import json
from decimal import Decimal
from schwifty import IBAN
gt = json.load(open('out_synth/ground_truth_synthetic.json'))
ax = {r['file']: r for r in json.load(open('/tmp/a_check/ground_truth.json'))}
bad = 0
seen = set()
for g in gt:
    if g['group'].startswith('A'):
        x = ax[g['file']]
        for k in ('invoice_number','netto','mwst','brutto','iban','ust_id','supplier_name'):
            if str(x[k]) != str(g[k]): print('XML MISMATCH', g['file'], k, x[k], g[k]); bad += 1
    # independent re-validation
    r = []
    if Decimal(g['netto']) + Decimal(g['mwst']) != Decimal(g['brutto']): r.append('netto_plus_mwst_ne_brutto')
    try: IBAN(g['iban'])
    except Exception: r.append('invalid_iban_checksum')
    if any(x not in ('19','7') for x in g['mwst_rates']): r.append('vat_rate_not_19_or_7')
    if not g['ust_id']: r.append('missing_ust_id')
    key = (g['supplier_name'], g['invoice_number'])
    if key in seen: r.append('duplicate_invoice_number')
    seen.add(key)
    if sorted(r) != sorted(g['expected_reasons']): print('RULE MISMATCH', g['file'], r, g['expected_reasons']); bad += 1
print('problems:', bad)
from collections import Counter
print(Counter((g['group'][0], g['expected_validation']) for g in gt))
print(Counter(x for g in gt for x in g['expected_reasons']))
