import sys, os, json
from pypdf import PdfReader
from lxml import etree
src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
NS = {'rsm':'urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100',
      'ram':'urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100',
      'udt':'urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100'}
def t(root, xp):
    r = root.xpath(xp, namespaces=NS)
    return r[0].strip() if r else None
rows = []
for f in sorted(os.listdir(src)):
    if not f.endswith('.pdf'): continue
    r = PdfReader(os.path.join(src, f))
    att = r.attachments
    xmlname = next((k for k in att if k.lower().endswith('.xml')), None)
    if not xmlname: rows.append({'file': f, 'error': 'no xml'}); continue
    data = att[xmlname][0]
    root = etree.fromstring(data)
    st = '//ram:ApplicableHeaderTradeSettlement'
    rows.append({
      'file': f, 'xml_name': xmlname,
      'invoice_number': t(root, '//rsm:ExchangedDocument/ram:ID/text()'),
      'type_code': t(root, '//rsm:ExchangedDocument/ram:TypeCode/text()'),
      'invoice_date': t(root, '//rsm:ExchangedDocument/ram:IssueDateTime/udt:DateTimeString/text()'),
      'supplier_name': t(root, '//ram:SellerTradeParty/ram:Name/text()'),
      'ust_id': t(root, "//ram:SellerTradeParty/ram:SpecifiedTaxRegistration/ram:ID[@schemeID='VA']/text()"),
      'iban': t(root, f'{st}/ram:SpecifiedTradeSettlementPaymentMeans/ram:PayeePartyCreditorFinancialAccount/ram:IBANID/text()'),
      'currency': t(root, f'{st}/ram:InvoiceCurrencyCode/text()'),
      'netto': t(root, f'{st}/ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:TaxBasisTotalAmount/text()'),
      'mwst': t(root, f'{st}/ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:TaxTotalAmount/text()'),
      'brutto': t(root, f'{st}/ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:GrandTotalAmount/text()'),
      'mwst_rates': sorted({x for x in root.xpath(f'{st}/ram:ApplicableTradeTax/ram:RateApplicablePercent/text()', namespaces=NS)}),
    })
    with open(os.path.join(out, f[:-4] + '.xml'), 'wb') as fh: fh.write(data)
json.dump(rows, open(os.path.join(out, 'ground_truth.json'), 'w'), ensure_ascii=False, indent=2)
for x in rows: print({k: x.get(k) for k in ('file','invoice_number','netto','mwst','brutto','mwst_rates','iban')})
