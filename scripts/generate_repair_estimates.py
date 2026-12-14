"""Generate synthetic, selectable-text PDFs using only the Python standard library.

Run: python scripts/generate_repair_estimates.py
Expected assessment results are maintained independently under tests/fixtures/.
"""

import json
from pathlib import Path
import textwrap

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data/repair_estimates"

# Quantities and unit prices are whole EUR; no tax, discounts or rounding rules.
REPAIRS = {
    "C001": ("atlas", "2022 Alder Compact", [
        ("Front bumper replacement", 1, 400),
        ("Left headlight replacement", 1, 250),
        ("Removal, fitting and alignment labour", 4, 50),
    ]),
    "C002": ("birch", "2021 Birch City", [
        ("Rear bumper repair", 1, 200),
        ("Rear bumper paint materials", 1, 100),
        ("Rear bumper preparation and labour", 3, 50),
    ]),
    "C003": ("cedar", "2020 Cedar Touring", [
        ("Roof hail dent removal", 8, 75),
        ("Bonnet hail dent removal", 6, 75),
        ("Panel finishing and inspection", 2, 75),
    ]),
    "C004": ("atlas", "2023 Dune Estate", [
        ("Front bumper replacement", 1, 650),
        ("Right front wing replacement", 1, 550),
        ("Paint and materials", 1, 300),
        ("Panel fitting labour", 10, 50),
    ]),
    "C005": ("birch", "2024 Elm Sedan", [
        ("Front bumper assembly replacement", 1, 900),
        ("Bonnet replacement", 1, 800),
        ("Front cooling assembly replacement", 1, 1000),
        ("Front panel paint and materials", 1, 600),
        ("Front-end dismantling and fitting labour", 24, 50),
    ]),
}
WORKSHOPS = {
    "atlas": "Atlas Panel Works (fictional)",
    "birch": "Birch Motor Care (fictional)",
    "cedar": "Cedar Dent Studio (fictional)",
}


def write_pdf(path, lines):
    """Write one A4 page with a standard Helvetica font and plain text operators.

    Each line is (x, y, font_size, text). Byte offsets are calculated after
    encoding; fixed content and no timestamps make output byte-reproducible.
    """
    commands = []
    for x, y, size, text in lines:
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        commands.append(f"BT /F1 {size} Tf 1 0 0 1 {x} {y} Tm ({escaped}) Tj ET")
    stream = "\n".join(commands).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode("ascii") + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    path.write_bytes(pdf)


def render_estimate(claim, document_id, variant):
    layout, vehicle, items = REPAIRS[claim["claim_id"]]
    total = sum(quantity * rate for _, quantity, rate in items)
    if total != claim["repair_estimate_eur"]:
        raise ValueError(f"Repair amounts no longer match {claim['claim_id']}")
    declared = total + 100 if variant == "incorrect_total" else total
    lines = []
    y = 800

    def add(text, size=11, x=42, gap=21):
        nonlocal y
        lines.append((x, y, size, text))
        y -= gap

    def incident():
        for line in textwrap.wrap(claim["incident_description"], width=82):
            add(line)

    registration = f"SYN-{claim['claim_id']}"
    add("SYNTHETIC DOCUMENT - ACADEMIC TEST DATA - NOT A REAL QUOTE", 10)
    add(WORKSHOPS[layout], 18, gap=32)
    if layout == "atlas":
        add("REPAIR ESTIMATE", 16)
        add(f"Estimate number: {document_id}")
        add(f"Estimate date: 2026-11-21 | Claim reference: {claim['claim_id']}")
        add(f"Vehicle: {vehicle} | Registration: {registration}")
        add(f"Incident date: {claim['incident_date']}")
        add("Reported incident:")
        incident()
        add("Repair description / Qty / Unit EUR / Amount EUR", 12, gap=28)
        for description, quantity, rate in items:
            add(description)
            add(f"{quantity} x {rate:.2f} EUR = {quantity * rate:.2f} EUR", x=65)
        if variant != "missing_total":
            add(f"Declared total: {declared:.2f} EUR", 14, gap=28)
    elif layout == "birch":
        add("CUSTOMER QUOTATION / BODYSHOP JOB CARD", 15)
        add(f"Quotation no.: {document_id} | Issued: 2026-11-21")
        add("Vehicle identification", 13)
        add(f"Model/year: {vehicle} | Plate: {registration}")
        add(f"Case: {claim['claim_id']} | Loss date: {claim['incident_date']}")
        add("Proposed operations and charges (EUR)", 13, gap=28)
        for index, (description, quantity, rate) in enumerate(items, 1):
            add(f"Operation {index}: {description}")
            add(f"Units {quantity} @ EUR {rate:.2f}; extended EUR {quantity * rate:.2f}", x=65)
        add("Customer account of damage:", 12)
        incident()
        if variant != "missing_total":
            add(f"Quotation grand total EUR {declared:.2f}", 14, gap=28)
    else:
        add("DAMAGE RESTORATION COST PROPOSAL", 15)
        add(f"Proposal / estimate no.: {document_id}")
        add(f"Prepared on: 2026-11-21 | File: {claim['claim_id']}")
        add("1. Damage narrative", 13)
        add(f"Event date: {claim['incident_date']}")
        incident()
        add("2. Subject vehicle", 13)
        add(f"{vehicle} | Vehicle registration {registration}")
        add("3. Restoration schedule - all prices in EUR", 13, gap=28)
        for description, quantity, rate in items:
            add(description)
            add(f"{quantity} units; price {rate:.2f} EUR; charge {quantity * rate:.2f} EUR", x=65)
        if variant != "missing_total":
            add(f"4. Total proposed cost: EUR {declared:.2f}", 14, gap=28)
    add("Amounts are final EUR charges. No additional tax, fees or discounts.", 10)
    lines.append((42, 35, 10, "SYNTHETIC: workshop, vehicle and registration are fictional. Not an invoice."))
    return lines


def generate(output_dir=OUTPUT):
    claims = json.loads((ROOT / "data/sample_claims.json").read_text(encoding="utf-8"))
    claims_by_id = {claim["claim_id"]: claim for claim in claims}
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = {}
    cases = [(claim_id, "valid") for claim_id in REPAIRS]
    cases += [("C001", "incorrect_total"), ("C002", "missing_total")]
    for claim_id, variant in cases:
        document_id = f"RE-{claim_id}-{variant.upper()}"
        filename = f"{document_id}.pdf"
        write_pdf(output_dir / filename, render_estimate(claims_by_id[claim_id], document_id, variant))
        manifest[document_id] = {"filename": filename, "claim_id": claim_id}
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    generated = generate()
    print(f"Generated {len(generated)} synthetic PDFs and manifest in {OUTPUT}")
