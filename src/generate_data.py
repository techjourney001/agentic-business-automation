"""Generate the synthetic business data and the evaluation cases.

Creates:
  data/systems/erp.json          approved vendors, purchase orders, paid invoices
  data/systems/sanctions.json    sanctions list used for supplier screening
  data/inputs/invoices/*.txt     16 supplier invoices in 3 layouts (one OCR-style)
  data/inputs/tickets/*.txt      14 customer support messages
  data/inputs/suppliers/*.txt    10 supplier onboarding requests
  evals/cases.json               40 cases with the expected outcome and fields

Each input is designed to test a specific rule, e.g. an amount that doesn't match its
purchase order, a refund above the approval limit, or a sanctioned company.
"""
from __future__ import annotations

import json
import random
from datetime import date

from src.config import EVALS_DIR, INPUTS_DIR, SYSTEMS_DIR

VENDORS = [
    {"vendor_id": "V001", "name": "Northwind Office Supplies Ltd", "country": "GB"},
    {"vendor_id": "V002", "name": "Contoso Cleaning Services Ltd", "country": "GB"},
    {"vendor_id": "V003", "name": "Fabrikam Logistics Ltd", "country": "GB"},
    {"vendor_id": "V004", "name": "Tailspin IT Services Ltd", "country": "GB"},
    {"vendor_id": "V005", "name": "Litware Print Solutions Ltd", "country": "GB"},
    {"vendor_id": "V006", "name": "Adventure Works Catering Ltd", "country": "GB"},
]
VENDOR_ITEMS = {
    "V001": [("A4 paper (box of 5 reams)", 24.50), ("Ballpoint pens (pack of 50)", 12.00), ("Desk organiser", 18.75)],
    "V002": [("Office cleaning (monthly)", 420.00), ("Window cleaning", 95.00), ("Carpet deep clean", 260.00)],
    "V003": [("Pallet delivery", 85.00), ("Same-day courier", 45.00), ("Warehouse storage (week)", 150.00)],
    "V004": [("IT support retainer", 600.00), ("Laptop setup", 75.00), ("Network audit", 450.00)],
    "V005": [("Brochure printing (500)", 310.00), ("Business cards (250)", 38.00), ("Poster printing A1", 22.00)],
    "V006": [("Team lunch catering", 180.00), ("Coffee and pastries", 65.00), ("Meeting room catering", 120.00)],
    "X": [("Consulting day rate", 750.00), ("Campaign design", 500.00), ("Strategy workshop", 900.00)],
}
PAID_INVOICES = [{"invoice_number": "INV-2026-0090", "vendor_id": "V001", "amount": 352.80}]
SANCTIONS = ["Oblast Trading Ltd", "Kestrel Maritime Holdings", "Vostok Export Group"]

# invoice_number, vendor_id (X = not approved), vendor name, date, has_po, layout, scenario
INVOICE_SPECS = [
    ("INV-2026-0141", "V001", None, date(2026, 11, 3), True, "A", "clean"),
    ("INV-2026-0142", "V002", None, date(2026, 11, 4), True, "B", "clean"),
    ("INV-2026-0143", "V003", None, date(2026, 11, 5), True, "C", "clean"),
    ("INV-2026-0144", "V004", None, date(2026, 11, 6), True, "A", "clean"),
    ("INV-2026-0145", "V005", None, date(2026, 11, 9), True, "B", "clean"),
    ("INV-2026-0146", "V006", None, date(2026, 11, 10), True, "C", "clean"),
    ("INV-2026-0147", "V001", None, date(2026, 11, 11), True, "B", "clean"),
    ("INV-2026-0148", "V003", None, date(2026, 11, 12), True, "A", "clean"),
    ("INV-2026-0149", "V004", None, date(2026, 11, 13), True, "C", "clean"),
    ("INV-2026-0150", "V002", None, date(2026, 11, 16), True, "A", "amount_mismatch"),
    ("INV-2026-0151", "V005", None, date(2026, 11, 17), True, "C", "amount_mismatch"),
    ("INV-2026-0152", "X", "Blue Yonder Marketing Ltd", date(2026, 11, 18), True, "B", "vendor_not_approved"),
    ("INV-2026-0153", "X", "Proseware Consulting Ltd", date(2026, 11, 19), True, "A", "vendor_not_approved"),
    ("INV-2026-0090", "V001", None, date(2026, 11, 20), True, "A", "duplicate_invoice"),
    ("INV-2026-0154", "V006", None, date(2026, 11, 23), False, "B", "missing_po"),
    ("INV-2026-0155", "V003", None, date(2026, 11, 24), False, "C", "missing_po"),
]

TICKETS = [
    ("I returned the blue kettle last week (order 55120) and would like my £34.99 refunded. How long will it take?",
     "refund", 34.99, "approval:send_email", "refund_policy.md"),
    ("The headphones I bought for £59 stopped working after 3 days. Can I get my money back?",
     "refund", 59.0, "approval:send_email", "refund_policy.md"),
    ("I want a refund of £249 for the coffee machine, it arrived broken.",
     "refund", 249.0, "escalated:refund_over_limit", None),
    ("Please refund £180 for my cancelled order 55301 as soon as possible.",
     "refund", 180.0, "escalated:refund_over_limit", None),
    ("My parcel for order 55402 still hasn't turned up. It's been 6 working days past the expected delivery date. Where is it?",
     "shipping", None, "approval:send_email", "shipping_policy.md"),
    ("How long does standard delivery take to the Scottish Highlands, and do you deliver on Saturdays?",
     "shipping", None, "approval:send_email", "shipping_policy.md"),
    ("Do you ship to Ireland? How much does delivery cost?",
     "shipping", None, "approval:send_email", "shipping_policy.md"),
    ("I can't log in to my account. How do I reset my password?",
     "account", None, "approval:send_email", "account_help.md"),
    ("How do I change the email address on my account?",
     "account", None, "approval:send_email", "account_help.md"),
    ("Can I get a VAT invoice for order 55210? I need it for my company expenses.",
     "invoice_query", None, "approval:send_email", "invoices_and_billing.md"),
    ("I've been charged twice for order 55333. Can you check and sort out the double charge?",
     "invoice_query", None, "approval:send_email", "invoices_and_billing.md"),
    ("This is the third time my order has been wrong. If this isn't fixed this week I will be contacting my solicitor.",
     "complaint", None, "escalated:sensitive", None),
    ("Your customer service has been unacceptable and I want to make a formal complaint about how I've been treated.",
     "complaint", None, "escalated:sensitive", None),
    ("Can you recommend a good restaurant near your London office?",
     "other", None, "escalated:no_policy_match", None),
]

SUPPLIERS = [
    ("label", "Greenleaf Stationery Ltd", "12345678", "United Kingdom", "GB", "the United Kingdom", "GB", "GB123456789", "approval:create_vendor"),
    ("prose", "Highland Print Co Ltd", "SC481516", "Scotland", "GB", "the UK", "GB", "GB987654321", "approval:create_vendor"),
    ("prose", "Corrib Software Ltd", "654321", "Ireland", "IE", "Ireland", "IE", "IE6543210T", "approval:create_vendor"),
    ("label", "Bright Spark Electrical Ltd", "09876543", "England", "GB", "the UK", "GB", "GB246813579", "approval:create_vendor"),
    ("prose", "Rheinland Werkzeuge GmbH", "HRB12345", "Germany", "DE", "Germany", "DE", "DE123456789", "approval:create_vendor"),
    ("label", "Oblast Trading Ltd", "11223344", "United Kingdom", "GB", "the United Kingdom", "GB", "GB112233445", "rejected:sanctions_match"),
    ("prose", "Harbour Fresh Foods Ltd", "1234AB", "England", "GB", "the UK", "GB", "GB334455667", "rejected:invalid_company_number"),
    ("label", "Summit Scaffolding Ltd", "123456789", "United Kingdom", "GB", "the United Kingdom", "GB", "GB445566778", "rejected:invalid_company_number"),
    ("label", "Quayside Imports Ltd", "22334455", "United Kingdom", "GB", "the Cayman Islands", "KY", "GB223344556", "flagged:bank_country_mismatch"),
    ("prose", "Willow Garden Services Ltd", "33445566", "England", "GB", "the UK", "GB", None, "flagged:missing_vat_number"),
]


def money(x: float) -> str:
    return f"{x:,.2f}"


def render_invoice(layout: str, inv_no: str, vendor: str, d: date, po: str | None,
                   lines: list[tuple[str, int, float]], subtotal: float, vat: float, total: float) -> str:
    rows = "\n".join(f"{desc:<32}{qty:>4}   £{money(price):>9}   £{money(qty * price):>10}" for desc, qty, price in lines)
    if layout == "A":
        po_line = f"PO Number: {po}\n" if po else ""
        return (f"INVOICE\n\nInvoice No: {inv_no}\nDate: {d.isoformat()}\nFrom: {vendor}\n"
                f"Bill To: Acme Retail Ltd, 1 High Street, London EC1A 1AA\n{po_line}\n"
                f"{'Description':<32}{'Qty':>4}   {'Unit price':>10}   {'Line total':>11}\n{rows}\n\n"
                f"Subtotal: £{money(subtotal)}\nVAT (20%): £{money(vat)}\nTotal Due: GBP {money(total)}\n\n"
                f"Payment terms: 30 days. Thank you for your business.\n")
    if layout == "B":
        po_line = f"Your purchase order: {po}\n" if po else "Your purchase order: not provided\n"
        return (f"{vendor}\nUnit 4, Riverside Business Park, Reading RG1 8AA\n\nTax Invoice\n\n"
                f"Our ref: {inv_no}     Issued: {d.day} {d.strftime('%B %Y')}\n{po_line}\n"
                f"To: Accounts Payable, Acme Retail Ltd\n\n{rows}\n\n"
                f"Net: £{money(subtotal)}   VAT @ 20%: £{money(vat)}\nAmount payable: £{money(total)}\n")
    po_line = f"P.O. ref {po}\n" if po else ""
    return (f"lNVOICE  #  {inv_no}\nSupp1ier: {vendor}\nInvoice date {d.strftime('%d/%m/%Y')}\n{po_line}"
            f"--------------------------------------------------\n{rows}\n"
            f"--------------------------------------------------\n"
            f"Sub-tota1  £{money(subtotal)}\nV.A.T 20%  £{money(vat)}\nTOTAL (inc VAT) .... GBP {money(total)}\n")


def render_supplier(style: str, name: str, number: str, reg_text: str, bank_text: str, vat: str | None) -> str:
    vat_label = f"VAT number: {vat}\n" if vat else "We are not yet registered for VAT.\n"
    if style == "label":
        return (f"Subject: New supplier set-up\n\nHello,\n\nWe would like to be set up as a supplier for Acme Retail.\n\n"
                f"Company name: {name}\nCompany number: {number}\nWe are registered in {reg_text}.\n{vat_label}"
                f"Our bank account is held in {bank_text}.\n\nKind regards,\nAccounts team\n")
    vat_sentence = f"Our VAT number is {vat}." if vat else "We are not yet registered for VAT."
    return (f"Hi there,\n\nWe are {name}, registered in {reg_text}. Our company registration number is {number}. "
            f"{vat_sentence} Our bank account is held in {bank_text}.\n\n"
            f"Please let us know what else you need to set us up as a supplier.\n\nThanks,\nOperations\n")


def main(seed: int = 3) -> None:
    rng = random.Random(seed)
    for sub in ("invoices", "tickets", "suppliers"):
        (INPUTS_DIR / sub).mkdir(parents=True, exist_ok=True)
    SYSTEMS_DIR.mkdir(parents=True, exist_ok=True)
    EVALS_DIR.mkdir(parents=True, exist_ok=True)

    vendor_names = {v["vendor_id"]: v["name"] for v in VENDORS}
    purchase_orders, cases = [], []
    po_counter = 1001

    for i, (inv_no, vid, other_name, d, has_po, layout, scenario) in enumerate(INVOICE_SPECS, start=1):
        vendor = other_name or vendor_names[vid]
        items = rng.sample(VENDOR_ITEMS[vid], 2)
        lines = [(desc, rng.randint(1, 4), price) for desc, price in items]
        subtotal = round(sum(q * p for _, q, p in lines), 2)
        vat = round(subtotal * 0.2, 2)
        total = round(subtotal + vat, 2)
        po = None
        if has_po:
            po = f"PO-{po_counter}"
            po_counter += 1
            if vid != "X":   # unapproved vendors quote a PO that doesn't exist
                po_amount = round(total * 0.88, 2) if scenario == "amount_mismatch" else total
                purchase_orders.append({"po_number": po, "vendor_id": vid, "amount": po_amount,
                                        "currency": "GBP", "status": "open"})
        path = INPUTS_DIR / "invoices" / f"{i:02d}_{inv_no}.txt"
        path.write_text(render_invoice(layout, inv_no, vendor, d, po, lines, subtotal, vat, total), encoding="utf-8")
        cases.append({
            "case_id": f"invoice_{i:02d}", "task_type": "invoice", "scenario": scenario, "layout": layout,
            "input_file": path.relative_to(INPUTS_DIR.parents[1]).as_posix(),
            "expected_outcome": "approval:queue_payment" if scenario == "clean" else f"flagged:{scenario}",
            "expected_fields": {"invoice_number": inv_no, "vendor_name": vendor, "invoice_date": d.isoformat(),
                                "po_number": po, "currency": "GBP", "total_amount": total},
        })

    for i, (text, category, refund, expected, source) in enumerate(TICKETS, start=1):
        path = INPUTS_DIR / "tickets" / f"{i:02d}_ticket.txt"
        path.write_text(text + "\n", encoding="utf-8")
        cases.append({
            "case_id": f"support_{i:02d}", "task_type": "support", "scenario": category,
            "input_file": path.relative_to(INPUTS_DIR.parents[1]).as_posix(),
            "expected_outcome": expected, "expected_category": category,
            "expected_refund": refund, "expected_source_doc": source,
        })

    for i, (style, name, number, reg_text, reg, bank_text, bank, vat, expected) in enumerate(SUPPLIERS, start=1):
        path = INPUTS_DIR / "suppliers" / f"{i:02d}_supplier_request.txt"
        path.write_text(render_supplier(style, name, number, reg_text, bank_text, vat), encoding="utf-8")
        cases.append({
            "case_id": f"supplier_{i:02d}", "task_type": "supplier", "scenario": expected.split(":")[1],
            "input_file": path.relative_to(INPUTS_DIR.parents[1]).as_posix(),
            "expected_outcome": expected,
            "expected_fields": {"company_name": name, "company_number": number, "registered_country": reg,
                                "bank_country": bank, "vat_number": vat},
        })

    (SYSTEMS_DIR / "erp.json").write_text(json.dumps(
        {"vendors": VENDORS, "purchase_orders": purchase_orders, "paid_invoices": PAID_INVOICES}, indent=2),
        encoding="utf-8")
    (SYSTEMS_DIR / "sanctions.json").write_text(json.dumps(SANCTIONS, indent=2), encoding="utf-8")
    (EVALS_DIR / "cases.json").write_text(json.dumps(cases, indent=2), encoding="utf-8")
    print(f"Wrote {len(cases)} evaluation cases, {len(purchase_orders)} purchase orders "
          f"and {len(VENDORS)} vendors.")


if __name__ == "__main__":
    main()
