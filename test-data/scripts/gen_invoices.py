"""Generate synthetic German invoices for the rechnung-intake-mistral-n8n test set.

Group A: 20 ZUGFeRD / Factur-X PDFs (EN 16931 CII XML embedded).
Group B: 20 plain PDFs (no XML), some with deliberate errors, some made to look scanned.
All companies, people, addresses and tax IDs are fictional.
"""
import io, json, os, random, subprocess, tempfile, datetime as dt
from decimal import Decimal, ROUND_HALF_UP
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.lib import colors
from schwifty import IBAN
import facturx
from PIL import Image, ImageFilter
import numpy as np

random.seed(42)
OUT = os.path.abspath(os.sys.argv[1] if len(os.sys.argv) > 1 else "out")
D2 = Decimal("0.01")
r2 = lambda x: Decimal(x).quantize(D2, ROUND_HALF_UP)


def valid_iban():
    bank = random.choice(["10010010", "12030000", "50010517", "20041111", "37040044"])
    acct = str(random.randint(10**9, 10**10 - 1))
    return str(IBAN.generate("DE", bank_code=bank, account_code=acct))


def broken_iban(iban):
    # change one digit of the account part -> checksum no longer matches
    i = len(iban) - 3
    d = str((int(iban[i]) + random.randint(1, 8)) % 10)
    return iban[:i] + d + iban[i + 1:]


def ust_check_digit(first8):
    # German USt-IdNr. check digit, ISO 7064 MOD 11,10 (as published by the BZSt)
    product = 10
    for ch in first8:
        total = (int(ch) + product) % 10 or 10
        product = (2 * total) % 11
    check = 11 - product
    return 0 if check == 10 else check


def ust_id():
    # draw 9 digits as before (keeps the random sequence, so all other data stays identical),
    # then replace the last digit with the real check digit (changed 23 Dec 2026)
    digits = str(random.randint(100000000, 999999999))
    return "DE" + digits[:8] + str(ust_check_digit(digits[:8]))


SUPPLIERS = [
    ("Havelblick Bürobedarf GmbH", "Uferstraße 12", "14467", "Potsdam"),
    ("Spreewerk Elektrotechnik GmbH", "Gewerbering 4", "03046", "Cottbus"),
    ("Nordlicht Druck & Medien KG", "Am Hafen 7", "18055", "Rostock"),
    ("Kiefernweg IT-Service UG", "Kiefernweg 21", "12623", "Berlin"),
    ("Brandenburger Bauprofi GmbH", "Industriestraße 88", "15745", "Wildau"),
    ("Lindenhof Catering GmbH", "Lindenallee 3", "10115", "Berlin"),
    ("Oderland Logistik GmbH", "Speicherstraße 15", "15230", "Frankfurt (Oder)"),
    ("Elbtal Reinigungsservice GmbH", "Elbufer 9", "01067", "Dresden"),
]
SUPPLIERS = [dict(name=n, street=s, zip=z, city=c, ust_id=ust_id(), iban=valid_iban()) for n, s, z, c in SUPPLIERS]

BUYERS = [
    ("Mustermann Consulting GmbH", "Friedrichstraße 100", "10117", "Berlin"),
    ("Kranich Architekten PartG", "Kastanienallee 45", "10435", "Berlin"),
    ("Blauwal Software AG", "Torstraße 140", "10119", "Berlin"),
    ("Sonnenhof Hotel GmbH", "Seestraße 2", "14467", "Potsdam"),
]
BUYERS = [dict(name=n, street=s, zip=z, city=c) for n, s, z, c in BUYERS]

ITEMS = [  # (description, unit price, VAT rate)
    ("Kopierpapier A4, 500 Blatt", "4.90", 19), ("Druckerpatrone schwarz", "29.90", 19),
    ("Bürostuhl ergonomisch", "249.00", 19), ("Wartung Netzwerk (Std.)", "85.00", 19),
    ("Laptop-Dockingstation", "139.00", 19), ("Fachbuch Bauphysik", "59.00", 7),
    ("Kaffee Bohnen 1 kg", "18.50", 7), ("Mineralwasser Kiste 12x0,75 l", "8.99", 7),
    ("Mittagsbuffet pro Person", "16.80", 19), ("Speditionskosten Palette", "120.00", 19),
    ("Unterhaltsreinigung Büro (Std.)", "32.00", 19), ("Flyer DIN A5, 1.000 Stk.", "74.00", 19),
    ("Fachzeitschrift Jahresabo", "96.00", 7), ("LED-Panel 60x60", "45.00", 19),
    ("Installation Elektrik (Std.)", "68.00", 19), ("Obstkorb Büro", "24.00", 7),
]


def fmt(x):  # German number format
    s = f"{Decimal(x):,.2f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def make_invoice(idx, supplier=None, number=None, rates=(19, 7)):
    sup = supplier or random.choice(SUPPLIERS)
    buyer = random.choice(BUYERS)
    date = dt.date(2026, random.randint(1, 11), random.randint(1, 28))
    lines = []
    for item in random.sample([i for i in ITEMS if i[2] in rates], random.randint(2, 5)):
        qty = Decimal(random.choice([1, 1, 2, 3, 4, 5, 10]))
        price = Decimal(item[1])
        lines.append(dict(desc=item[0], qty=qty, price=price, rate=item[2], net=r2(qty * price)))
    groups = {}
    for l in lines:
        groups[l["rate"]] = groups.get(l["rate"], Decimal(0)) + l["net"]
    taxes = {rate: (base, r2(base * rate / 100)) for rate, base in sorted(groups.items(), reverse=True)}
    netto = sum(l["net"] for l in lines)
    mwst = sum(t for _, t in taxes.values())
    return dict(
        invoice_number=number or f"RE-2026-{random.randint(1000, 9999)}",
        invoice_date=date, due_date=date + dt.timedelta(days=14),
        supplier=dict(sup), buyer=buyer, lines=lines, taxes=taxes,
        netto=netto, mwst=mwst, brutto=netto + mwst, currency="EUR",
    )


# ---------------------------------------------------------------- PDF layouts
def draw(inv, layout):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    W, H = A4
    s, b = inv["supplier"], inv["buyer"]
    p = inv.get("printed", {})  # values as printed (may contain deliberate errors)
    netto, mwst, brutto = p.get("netto", inv["netto"]), p.get("mwst", inv["mwst"]), p.get("brutto", inv["brutto"])
    taxes = p.get("taxes", inv["taxes"])
    ust = p.get("ust_id", s["ust_id"])
    iban = p.get("iban", s["iban"])

    if layout == 0:  # classic
        c.setFont("Helvetica-Bold", 15); c.drawString(20*mm, H-25*mm, s["name"])
        c.setFont("Helvetica", 9)
        c.drawString(20*mm, H-31*mm, f'{s["street"]} · {s["zip"]} {s["city"]}')
        y_addr, x_meta = H-55*mm, 130*mm
    elif layout == 1:  # coloured header bar
        c.setFillColor(colors.HexColor("#1f4e79")); c.rect(0, H-32*mm, W, 32*mm, fill=1, stroke=0)
        c.setFillColor(colors.white); c.setFont("Helvetica-Bold", 17); c.drawString(20*mm, H-18*mm, s["name"])
        c.setFont("Helvetica", 9); c.drawString(20*mm, H-25*mm, f'{s["street"]}, {s["zip"]} {s["city"]}')
        c.setFillColor(colors.black)
        y_addr, x_meta = H-50*mm, 125*mm
    else:  # compact, right-aligned sender
        c.setFont("Times-Bold", 14); c.drawRightString(W-20*mm, H-22*mm, s["name"])
        c.setFont("Times-Roman", 9); c.drawRightString(W-20*mm, H-27*mm, s["street"])
        c.drawRightString(W-20*mm, H-31*mm, f'{s["zip"]} {s["city"]}')
        y_addr, x_meta = H-48*mm, 125*mm

    font = "Times-Roman" if layout == 2 else "Helvetica"
    bold = "Times-Bold" if layout == 2 else "Helvetica-Bold"
    c.setFont(font, 7); c.drawString(20*mm, y_addr+6*mm, f'{s["name"]} · {s["street"]} · {s["zip"]} {s["city"]}')
    c.setFont(font, 10)
    for i, t in enumerate([b["name"], b["street"], f'{b["zip"]} {b["city"]}']):
        c.drawString(20*mm, y_addr - i*5*mm, t)
    meta = [("Rechnungsnummer", inv["invoice_number"]),
            ("Rechnungsdatum", inv["invoice_date"].strftime("%d.%m.%Y")),
            ("Fällig am", inv["due_date"].strftime("%d.%m.%Y"))]
    for i, (k, v) in enumerate(meta):
        c.drawString(x_meta, y_addr - i*5*mm, k + ":"); c.drawRightString(W-20*mm, y_addr - i*5*mm, v)

    y = y_addr - 25*mm
    c.setFont(bold, 14); c.drawString(20*mm, y, "Rechnung"); y -= 10*mm
    c.setFont(bold, 9)
    cols = [20*mm, 30*mm, 118*mm, 135*mm, 160*mm, W-20*mm]
    for x, t in zip(cols, ["Pos.", "Beschreibung", "Menge", "Einzelpreis", "MwSt"]):
        c.drawString(x, y, t)
    c.drawRightString(cols[5], y, "Gesamt netto")
    c.line(20*mm, y-2*mm, W-20*mm, y-2*mm); y -= 7*mm
    c.setFont(font, 9)
    for i, l in enumerate(inv["lines"], 1):
        c.drawString(cols[0], y, str(i)); c.drawString(cols[1], y, l["desc"])
        c.drawString(cols[2], y, str(l["qty"])); c.drawString(cols[3], y, fmt(l["price"]) + " €")
        c.drawString(cols[4], y, f'{p.get("line_rate", {}).get(i, l["rate"])} %')
        c.drawRightString(cols[5], y, fmt(l["net"]) + " €"); y -= 6*mm
    c.line(110*mm, y, W-20*mm, y); y -= 7*mm

    def row(label, val, boldrow=False):
        nonlocal y
        c.setFont(bold if boldrow else font, 10)
        c.drawString(110*mm, y, label); c.drawRightString(W-20*mm, y, fmt(val) + " €"); y -= 6*mm
    row("Summe netto", netto)
    for rate, (base, tax) in taxes.items():
        row(f"zzgl. {rate} % MwSt auf {fmt(base)} €", tax)
    row("Rechnungsbetrag brutto", brutto, True)

    y -= 8*mm; c.setFont(font, 9)
    c.drawString(20*mm, y, f'Bitte überweisen Sie den Betrag bis zum {inv["due_date"].strftime("%d.%m.%Y")} unter Angabe der Rechnungsnummer.')
    # footer
    c.setFont(font, 7.5); c.line(20*mm, 25*mm, W-20*mm, 25*mm)
    c.drawString(20*mm, 20*mm, f'{s["name"]} · {s["street"]} · {s["zip"]} {s["city"]}')
    c.drawString(20*mm, 16*mm, (f"USt-IdNr.: {ust}" if ust else "") )
    c.drawString(100*mm, 16*mm, f"IBAN: {iban}")
    c.drawString(20*mm, 12*mm, "Fiktive Testrechnung – keine echten Personen oder Unternehmen.")
    c.showPage(); c.save()
    return buf.getvalue()


def scanify(pdf_bytes):
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "in.pdf"); open(src, "wb").write(pdf_bytes)
        subprocess.run(["pdftoppm", "-r", "150", "-gray", "-png", "-singlefile", src, os.path.join(d, "p")], check=True)
        img = Image.open(os.path.join(d, "p.png")).convert("L")
    img = img.rotate(random.uniform(-1.8, 1.8), resample=Image.BICUBIC, expand=False, fillcolor=245)
    a = np.asarray(img).astype(np.int16)
    a = a + np.random.default_rng(len(pdf_bytes)).normal(0, 9, a.shape).astype(np.int16)
    a = np.clip(a * 0.92 + 12, 0, 255).astype(np.uint8)  # greyish paper
    img = Image.fromarray(a).filter(ImageFilter.GaussianBlur(0.6))
    out = io.BytesIO(); img.save(out, format="PDF", resolution=150)
    return out.getvalue()


# ---------------------------------------------------------------- CII XML
def cii_xml(inv):
    s, b = inv["supplier"], inv["buyer"]
    d = lambda x: x.strftime("%Y%m%d")
    e = lambda x: escape(str(x))
    lines = ""
    for i, l in enumerate(inv["lines"], 1):
        lines += f"""
    <ram:IncludedSupplyChainTradeLineItem>
      <ram:AssociatedDocumentLineDocument><ram:LineID>{i}</ram:LineID></ram:AssociatedDocumentLineDocument>
      <ram:SpecifiedTradeProduct><ram:Name>{e(l["desc"])}</ram:Name></ram:SpecifiedTradeProduct>
      <ram:SpecifiedLineTradeAgreement><ram:NetPriceProductTradePrice><ram:ChargeAmount>{l["price"]}</ram:ChargeAmount></ram:NetPriceProductTradePrice></ram:SpecifiedLineTradeAgreement>
      <ram:SpecifiedLineTradeDelivery><ram:BilledQuantity unitCode="H87">{l["qty"]}</ram:BilledQuantity></ram:SpecifiedLineTradeDelivery>
      <ram:SpecifiedLineTradeSettlement>
        <ram:ApplicableTradeTax><ram:TypeCode>VAT</ram:TypeCode><ram:CategoryCode>S</ram:CategoryCode><ram:RateApplicablePercent>{l["rate"]}.00</ram:RateApplicablePercent></ram:ApplicableTradeTax>
        <ram:SpecifiedTradeSettlementLineMonetarySummation><ram:LineTotalAmount>{l["net"]}</ram:LineTotalAmount></ram:SpecifiedTradeSettlementLineMonetarySummation>
      </ram:SpecifiedLineTradeSettlement>
    </ram:IncludedSupplyChainTradeLineItem>"""
    taxes = "".join(f"""
      <ram:ApplicableTradeTax><ram:CalculatedAmount>{t}</ram:CalculatedAmount><ram:TypeCode>VAT</ram:TypeCode><ram:BasisAmount>{base}</ram:BasisAmount><ram:CategoryCode>S</ram:CategoryCode><ram:RateApplicablePercent>{rate}.00</ram:RateApplicablePercent></ram:ApplicableTradeTax>"""
                    for rate, (base, t) in inv["taxes"].items())
    addr = lambda p: f"<ram:PostalTradeAddress><ram:PostcodeCode>{p['zip']}</ram:PostcodeCode><ram:LineOne>{e(p['street'])}</ram:LineOne><ram:CityName>{e(p['city'])}</ram:CityName><ram:CountryID>DE</ram:CountryID></ram:PostalTradeAddress>"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100" xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100" xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100" xmlns:qdt="urn:un:unece:uncefact:data:standard:QualifiedDataType:100">
  <rsm:ExchangedDocumentContext><ram:GuidelineSpecifiedDocumentContextParameter><ram:ID>urn:cen.eu:en16931:2017</ram:ID></ram:GuidelineSpecifiedDocumentContextParameter></rsm:ExchangedDocumentContext>
  <rsm:ExchangedDocument>
    <ram:ID>{e(inv["invoice_number"])}</ram:ID><ram:TypeCode>380</ram:TypeCode>
    <ram:IssueDateTime><udt:DateTimeString format="102">{d(inv["invoice_date"])}</udt:DateTimeString></ram:IssueDateTime>
  </rsm:ExchangedDocument>
  <rsm:SupplyChainTradeTransaction>{lines}
    <ram:ApplicableHeaderTradeAgreement>
      <ram:BuyerReference>{e(b["name"][:20])}</ram:BuyerReference>
      <ram:SellerTradeParty><ram:Name>{e(s["name"])}</ram:Name>{addr(s)}<ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">{s["ust_id"]}</ram:ID></ram:SpecifiedTaxRegistration></ram:SellerTradeParty>
      <ram:BuyerTradeParty><ram:Name>{e(b["name"])}</ram:Name>{addr(b)}</ram:BuyerTradeParty>
    </ram:ApplicableHeaderTradeAgreement>
    <ram:ApplicableHeaderTradeDelivery><ram:ActualDeliverySupplyChainEvent><ram:OccurrenceDateTime><udt:DateTimeString format="102">{d(inv["invoice_date"])}</udt:DateTimeString></ram:OccurrenceDateTime></ram:ActualDeliverySupplyChainEvent></ram:ApplicableHeaderTradeDelivery>
    <ram:ApplicableHeaderTradeSettlement>
      <ram:InvoiceCurrencyCode>EUR</ram:InvoiceCurrencyCode>
      <ram:SpecifiedTradeSettlementPaymentMeans><ram:TypeCode>58</ram:TypeCode><ram:PayeePartyCreditorFinancialAccount><ram:IBANID>{s["iban"]}</ram:IBANID></ram:PayeePartyCreditorFinancialAccount></ram:SpecifiedTradeSettlementPaymentMeans>{taxes}
      <ram:SpecifiedTradePaymentTerms><ram:DueDateDateTime><udt:DateTimeString format="102">{d(inv["due_date"])}</udt:DateTimeString></ram:DueDateDateTime></ram:SpecifiedTradePaymentTerms>
      <ram:SpecifiedTradeSettlementHeaderMonetarySummation>
        <ram:LineTotalAmount>{inv["netto"]}</ram:LineTotalAmount>
        <ram:TaxBasisTotalAmount>{inv["netto"]}</ram:TaxBasisTotalAmount>
        <ram:TaxTotalAmount currencyID="EUR">{inv["mwst"]}</ram:TaxTotalAmount>
        <ram:GrandTotalAmount>{inv["brutto"]}</ram:GrandTotalAmount>
        <ram:DuePayableAmount>{inv["brutto"]}</ram:DuePayableAmount>
      </ram:SpecifiedTradeSettlementHeaderMonetarySummation>
    </ram:ApplicableHeaderTradeSettlement>
  </rsm:SupplyChainTradeTransaction>
</rsm:CrossIndustryInvoice>""".encode()


def gt_row(inv, file, group, scanned=False, expected="pass", reasons=()):
    p = inv.get("printed", {})
    taxes = p.get("taxes", inv["taxes"])
    return dict(
        file=file, group=group, scanned_look=scanned,
        invoice_number=inv["invoice_number"], invoice_date=inv["invoice_date"].isoformat(),
        due_date=inv["due_date"].isoformat(),
        supplier_name=inv["supplier"]["name"], buyer_name=inv["buyer"]["name"],
        ust_id=p.get("ust_id", inv["supplier"]["ust_id"]), iban=p.get("iban", inv["supplier"]["iban"]),
        currency="EUR",
        netto=str(p.get("netto", inv["netto"])), mwst=str(p.get("mwst", inv["mwst"])),
        brutto=str(p.get("brutto", inv["brutto"])),
        mwst_rates=sorted({str(r) for r in taxes}, reverse=True),
        expected_validation=expected, expected_reasons=list(reasons),
    )


def main():
    a_dir, b_dir = os.path.join(OUT, "A_zugferd_synthetic"), os.path.join(OUT, "B_plain_pdf_synthetic")
    os.makedirs(a_dir, exist_ok=True); os.makedirs(b_dir, exist_ok=True)
    gt = []

    # ---- Group A: 20 ZUGFeRD; A19/A20 repeat the number of A03/A07 from the same supplier
    a_invs = []
    for i in range(1, 21):
        if i == 19: inv = make_invoice(i, supplier=a_invs[2]["supplier"], number=a_invs[2]["invoice_number"])
        elif i == 20: inv = make_invoice(i, supplier=a_invs[6]["supplier"], number=a_invs[6]["invoice_number"])
        else: inv = make_invoice(i)
        a_invs.append(inv)
        name = f"A{i:02d}_{inv['invoice_number']}.pdf"
        pdf = draw(inv, i % 3)
        xml = cii_xml(inv)
        out = facturx.generate_from_binary(pdf, xml, flavor="factur-x", level="en16931", check_xsd=True)
        open(os.path.join(a_dir, name), "wb").write(out)
        dup = i in (19, 20)
        gt.append(gt_row(inv, name, "A_zugferd_synthetic", expected="fail" if dup else "pass",
                         reasons=["duplicate_invoice_number"] if dup else ()))

    # ---- Group B: 20 plain PDFs with planned errors
    plan = (["ok"] * 9 + ["wrong_total"] * 3 + ["invalid_iban"] * 2 + ["invalid_vat_rate"] * 2
            + ["missing_ust_id"] * 2 + ["duplicate"] * 2)
    random.shuffle(plan)
    # make sure duplicates come after at least one earlier invoice
    while plan.index("duplicate") < 2: random.shuffle(plan)
    scanned_idx = set(random.sample(range(1, 21), 6))
    b_invs = []
    for i, kind in enumerate(plan, 1):
        if kind == "duplicate":
            src = random.choice(b_invs)
            inv = make_invoice(i, supplier=src["supplier"], number=src["invoice_number"])
        else:
            inv = make_invoice(i)
        printed, reasons = {}, []
        if kind == "wrong_total":
            off = r2(random.choice([Decimal("10.00"), Decimal("1.00"), Decimal("0.90"), Decimal("100.00")]))
            printed["brutto"] = inv["brutto"] + off
            reasons = ["netto_plus_mwst_ne_brutto"]
        elif kind == "invalid_iban":
            printed["iban"] = broken_iban(inv["supplier"]["iban"]); reasons = ["invalid_iban_checksum"]
        elif kind == "invalid_vat_rate":
            # 16 % (old Corona rate, not valid in 2026) applied on the 19 % group
            rate_old = max(inv["taxes"])
            base, _ = inv["taxes"][rate_old]
            new_taxes = {(16 if r == rate_old else r): v for r, v in inv["taxes"].items()}
            new_taxes[16] = (base, r2(base * 16 / 100))
            printed["taxes"] = new_taxes
            printed["mwst"] = sum(t for _, t in new_taxes.values())
            printed["brutto"] = inv["netto"] + printed["mwst"]
            printed["line_rate"] = {n: 16 for n, l in enumerate(inv["lines"], 1) if l["rate"] == rate_old}
            reasons = ["vat_rate_not_19_or_7"]
        elif kind == "missing_ust_id":
            printed["ust_id"] = None; reasons = ["missing_ust_id"]
        elif kind == "duplicate":
            reasons = ["duplicate_invoice_number"]
        inv["printed"] = printed
        b_invs.append(inv)
        scanned = i in scanned_idx
        name = f"B{i:02d}_{inv['invoice_number']}{'_scan' if scanned else ''}.pdf"
        pdf = draw(inv, (i + 1) % 3)
        if scanned: pdf = scanify(pdf)
        open(os.path.join(b_dir, name), "wb").write(pdf)
        gt.append(gt_row(inv, name, "B_plain_pdf_synthetic", scanned, "fail" if reasons else "pass", reasons))

    json.dump(gt, open(os.path.join(OUT, "ground_truth_synthetic.json"), "w"), ensure_ascii=False, indent=2)
    print(len(gt), "invoices written")


if __name__ == "__main__":
    main()
