"""Generate the workshop estimate PDFs for the 15-case challenge dataset.

Run from the repository root:

    python -s scripts/generate_challenge_estimates.py

The document specifications are read from the answer key
(data/eval_dataset_challenge_15_answer_key.json), so the PDFs and the expected
extraction values cannot drift apart. The participant inputs
(data/eval_dataset_challenge_15.json) only point to the generated files.

This extends scripts/generate_estimates.py without changing it: the original
30-case PDFs keep their bytes. Its money format, synthetic footer, scan settings
and the original ("classic") layout are reused. Output is byte-for-byte
reproducible (ReportLab invariant mode, fixed seeds), so SHA-256 hashes stay stable.

Layouts (document.layout), one per fictional workshop:
  classic      the original 30-case layout
  letterhead   centred letterhead, info box top right, qty x unit price table, VAT included
  sidebar      shaded left column with reference and date, total box at the top, sections
  dealer       header band with page numbers, net prices, VAT added on the last page, multipage
  garage_form  small garage form, reference box top right, date at the bottom, comma decimals

Render modes (document.render): text, scan (image-only, no text layer) and
copy (byte copy of a historical estimate, for the duplicate check).
"""

import argparse
import hashlib
import io
import json
import random
import sys
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfgen import canvas

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate_estimates as original  # noqa: E402  (shared helpers of the 30-case generator)

ROOT = original.ROOT
ANSWER_KEY = ROOT / "data" / "eval_dataset_challenge_15_answer_key.json"
DEFAULT_OUTPUT = ROOT / "data" / "challenge_estimates"

PAGE_WIDTH, PAGE_HEIGHT = A4
VAT_RATE = Decimal("0.22")
CENT = Decimal("0.01")
DOCUMENT_TITLE = "Repair estimate"  # neutral PDF metadata, the same for every file

FONT_FILES = {  # PIL fonts for the scan renderer (Bitstream Vera ships with ReportLab)
    "Helvetica": "Vera.ttf", "Helvetica-Bold": "VeraBd.ttf",
    "Helvetica-Oblique": "VeraIt.ttf", "Helvetica-BoldOblique": "VeraBI.ttf",
}


# ------------------------------------------------------------------ amounts and dates

def cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def items_sum(items: list[dict]) -> Decimal:
    return sum((item["amount_eur"] for item in items), Decimal("0"))


def added_vat(items: list[dict]) -> Decimal:
    """VAT printed by layouts with net prices (vat_mode "added")."""
    return cents(items_sum(items) * VAT_RATE)


def included_vat(total: Decimal) -> Decimal:
    """VAT share printed for information by layouts with gross prices (vat_mode "included")."""
    return cents(total * VAT_RATE / (1 + VAT_RATE))


def money_en(amount: Decimal) -> str:
    return original.money(amount)  # 1,234.56


def money_eu(amount: Decimal) -> str:
    return f"{amount:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")  # 1.234,56


def quantity(value: Decimal | int, decimal_comma: bool = False) -> str:
    text = format(Decimal(value).normalize(), "f")  # 1 -> "1", 3.50 -> "3.5"
    return text.replace(".", ",") if decimal_comma else text


def parse_day(value: str) -> date:
    return date.fromisoformat(value)


def dotted(value: str) -> str:
    return parse_day(value).strftime("%d.%m.%Y")


def spaced(value: str) -> str:
    day = parse_day(value)
    return f"{day.day}. {day.month}. {day.year}"


def long_date(value: str) -> str:
    day = parse_day(value)
    return f"{day.day} {day.strftime('%B')} {day.year}"


# ------------------------------------------------------------------ drawing operations

class Doc:
    """Pages of simple drawing operations, shared by the text and the scan renderer.

    ("text", x, y, string, font, size, align, gray)   align: left, right or centre
    ("line", x1, y1, x2, y2, width, gray)
    ("rect", x, y, w, h, fill, stroke, width)        fill/stroke: grey level 0-1 or None
    ("circle", x, y, r, width, gray)
    ("path", [(x, y), ...], width, gray)
    Coordinates are PDF points from the bottom-left corner.
    """

    def __init__(self):
        self.pages: list[list[tuple]] = []
        self.new_page()

    def new_page(self) -> None:
        self.ops: list[tuple] = []
        self.pages.append(self.ops)

    def text(self, x, y, string, font="Helvetica", size=9.0, align="left", gray=0.0):
        self.ops.append(("text", x, y, string, font, size, align, gray))

    def line(self, x1, y1, x2, y2, width=0.6, gray=0.0):
        self.ops.append(("line", x1, y1, x2, y2, width, gray))

    def rect(self, x, y, w, h, fill=None, stroke=0.0, width=0.6):
        self.ops.append(("rect", x, y, w, h, fill, stroke, width))

    def circle(self, x, y, r, width=1.2, gray=0.3):
        self.ops.append(("circle", x, y, r, width, gray))

    def path(self, points, width=0.9, gray=0.15):
        self.ops.append(("path", points, width, gray))

    def wrapped(self, x, y, string, width, font="Helvetica", size=8.5, leading=11.0, gray=0.0) -> float:
        for line in simpleSplit(string, font, size, width):
            self.text(x, y, line, font, size, gray=gray)
            y -= leading
        return y

    def footer(self, left=56, right=PAGE_WIDTH - 56, y=28):
        for line in simpleSplit(original.FOOTER, "Helvetica-Oblique", 7, right - left):
            self.text(left, y, line, "Helvetica-Oblique", 7, gray=0.35)
            y -= 9


def render_text(doc: Doc) -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4, invariant=1)
    pdf.setTitle(DOCUMENT_TITLE)
    pdf.setAuthor("AIS Group 9 synthetic test data")
    for ops in doc.pages:
        for op in ops:
            kind = op[0]
            if kind == "text":
                _, x, y, string, font, size, align, gray = op
                pdf.setFillGray(gray)
                pdf.setFont(font, size)
                draw = {"left": pdf.drawString, "right": pdf.drawRightString,
                        "centre": pdf.drawCentredString}[align]
                draw(x, y, string)
            elif kind == "line":
                _, x1, y1, x2, y2, width, gray = op
                pdf.setStrokeGray(gray)
                pdf.setLineWidth(width)
                pdf.line(x1, y1, x2, y2)
            elif kind == "rect":
                _, x, y, w, h, fill, stroke, width = op
                if fill is not None:
                    pdf.setFillGray(fill)
                if stroke is not None:
                    pdf.setStrokeGray(stroke)
                pdf.setLineWidth(width)
                pdf.rect(x, y, w, h, stroke=int(stroke is not None), fill=int(fill is not None))
            elif kind == "circle":
                _, x, y, r, width, gray = op
                pdf.setStrokeGray(gray)
                pdf.setLineWidth(width)
                pdf.circle(x, y, r, stroke=1, fill=0)
            elif kind == "path":
                _, points, width, gray = op
                pdf.setStrokeGray(gray)
                pdf.setLineWidth(width)
                path = pdf.beginPath()
                path.moveTo(*points[0])
                for point in points[1:]:
                    path.lineTo(*point)
                pdf.drawPath(path, stroke=1, fill=0)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def render_scan(doc: Doc, seed: int) -> bytes:
    """Rasterise every page to a greyscale JPEG and wrap it in a PDF without a text layer."""
    scale = original.SCAN_DPI / 72
    fonts: dict[tuple, ImageFont.FreeTypeFont] = {}
    rng = random.Random(seed)
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4, invariant=1)
    pdf.setTitle(DOCUMENT_TITLE)

    def point(x, y):
        return x * scale, (PAGE_HEIGHT - y) * scale

    for ops in doc.pages:
        image = Image.new("L", (round(PAGE_WIDTH * scale), round(PAGE_HEIGHT * scale)), 246)
        draw = ImageDraw.Draw(image)
        for op in ops:
            kind = op[0]
            if kind == "text":
                _, x, y, string, font, size, align, gray = op
                key = (font, size)
                if key not in fonts:
                    fonts[key] = ImageFont.truetype(str(original.FONT_DIR / FONT_FILES[font]), round(size * scale))
                anchor = {"left": "ls", "right": "rs", "centre": "ms"}[align]
                draw.text(point(x, y), string, fill=round(25 + gray * 200), font=fonts[key], anchor=anchor)
            elif kind == "line":
                _, x1, y1, x2, y2, width, gray = op
                draw.line([point(x1, y1), point(x2, y2)], fill=round(40 + gray * 180), width=max(1, round(width * scale)))
            elif kind == "rect":
                _, x, y, w, h, fill, stroke, width = op
                (left, top), (right, bottom) = point(x, y + h), point(x + w, y)
                draw.rectangle([left, top, right, bottom],
                               fill=None if fill is None else round(fill * 246),
                               outline=None if stroke is None else round(40 + stroke * 180),
                               width=max(1, round(width * scale)))
            elif kind == "circle":
                _, x, y, r, width, gray = op
                cx, cy = point(x, y)
                draw.ellipse([cx - r * scale, cy - r * scale, cx + r * scale, cy + r * scale],
                             outline=round(40 + gray * 180), width=max(1, round(width * scale)))
            elif kind == "path":
                _, points, width, gray = op
                draw.line([point(*p) for p in points], fill=round(40 + gray * 180),
                          width=max(1, round(width * scale)), joint="curve")
        # Scanner artefacts: light speckles, a slight tilt and softening. The page stays readable.
        pixels = image.load()
        for _ in range(2500):
            px, py = rng.randrange(image.width), rng.randrange(image.height)
            pixels[px, py] = rng.randrange(150, 235)
        image = image.rotate(-0.7, resample=Image.Resampling.BICUBIC, fillcolor=246)
        image = image.filter(ImageFilter.GaussianBlur(0.6))
        jpeg = io.BytesIO()
        image.save(jpeg, format="JPEG", quality=original.SCAN_JPEG_QUALITY)
        jpeg.seek(0)
        pdf.drawImage(ImageReader(jpeg), 0, 0, width=PAGE_WIDTH, height=PAGE_HEIGHT)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


# ------------------------------------------------------------------ layouts

def section_order(items: list[dict]) -> list[str]:
    order = []
    for item in items:
        if item["section"] not in order:
            order.append(item["section"])
    return order


def letterhead(spec: dict) -> Doc:
    """Body shop letterhead: name centred, quotation box top right, total bottom right."""
    doc, shop, vehicle = Doc(), spec["workshop"], spec["vehicle"]
    left, right = 56, PAGE_WIDTH - 56
    centre = PAGE_WIDTH / 2
    doc.text(centre, 800, shop["name"], "Helvetica-Bold", 18, "centre")
    doc.text(centre, 785, f"{shop['address']}  |  Tel. {shop['phone']}  |  {shop['vat_id']}",
             size=8.5, align="centre", gray=0.25)
    doc.line(left, 775, right, 775, 1.4)
    doc.line(left, 772, right, 772, 0.5)

    doc.text(left, 735, "QUOTATION", "Helvetica-Bold", 15)
    box_x = 345
    doc.rect(box_x, 690, right - box_x, 62, stroke=0.0, width=0.8)
    rows = [("Quotation no.", spec["reference"]), ("Date", dotted(spec["estimate_date"])),
            ("Valid until", dotted((parse_day(spec["estimate_date"]) + timedelta(days=30)).isoformat()))]
    y = 736
    for label, value in rows:
        doc.text(box_x + 10, y, label, size=8.5, gray=0.3)
        doc.text(right - 10, y, value, "Helvetica-Bold", 9.5, "right")
        y -= 17

    doc.text(left, 705, "Customer", "Helvetica-Bold", 9)
    doc.text(left, 692, spec["customer"], size=9)
    y = 664
    doc.text(left, y, "Vehicle", "Helvetica-Bold", 9)
    details = [vehicle["description"], f"Reg. no. {vehicle['plate']}   VIN {vehicle['vin']}",
               f"Odometer {vehicle['mileage_km']:,} km"]
    if spec.get("damage_date_note"):
        details.append(f"Date of damage (customer): {spec['damage_date_note']}")
    for value in details:
        y -= 13
        doc.text(left, y, value, size=9)

    y -= 30
    columns = {"pos": left + 4, "desc": left + 30, "qty": 380, "unit": 455, "amount": right - 4}
    doc.rect(left, y - 5, right - left, 18, fill=0.88, stroke=None)
    doc.text(columns["pos"], y, "Pos", "Helvetica-Bold", 8.5)
    doc.text(columns["desc"], y, "Description", "Helvetica-Bold", 8.5)
    doc.text(columns["qty"], y, "Qty", "Helvetica-Bold", 8.5, "right")
    doc.text(columns["unit"], y, "Unit price", "Helvetica-Bold", 8.5, "right")
    doc.text(columns["amount"], y, "Amount EUR", "Helvetica-Bold", 8.5, "right")
    y -= 20
    for number, item in enumerate(spec["line_items"], start=1):
        doc.text(columns["pos"], y, f"{number:02d}", size=9)
        doc.text(columns["desc"], y, item["description"], size=9)
        doc.text(columns["qty"], y, f"{quantity(item['qty'])} {item['unit']}", size=9, align="right")
        doc.text(columns["unit"], y, money_en(item["unit_price_eur"]), size=9, align="right")
        doc.text(columns["amount"], y, money_en(item["amount_eur"]), size=9, align="right")
        y -= 16
    doc.line(left, y + 8, right, y + 8, 0.8)

    total = spec["stated_total_eur"]
    y -= 12
    doc.text(400, y, "Total EUR (VAT incl.)", "Helvetica-Bold", 11, "right")
    doc.text(right - 4, y, money_en(total), "Helvetica-Bold", 11, "right")
    y -= 14
    doc.text(right - 4, y, f"incl. VAT 22%: {money_en(included_vat(total))}", size=8, align="right", gray=0.3)
    if spec.get("excess"):
        excess = spec["excess"]
        y -= 20
        doc.text(400, y, excess["label"], size=9, align="right")
        doc.text(right - 4, y, f"-{money_en(excess['amount_eur'])}", size=9, align="right")
        y -= 14
        doc.text(400, y, "Balance to be invoiced to insurer", "Helvetica-Bold", 9, "right")
        doc.text(right - 4, y, money_en(total - excess["amount_eur"]), "Helvetica-Bold", 9, "right")

    y -= 34
    if spec["notes"]:
        doc.text(left, y, "Remarks", "Helvetica-Bold", 9)
        y -= 13
        for note in spec["notes"]:
            y = doc.wrapped(left, y, note, right - left, size=8.5) - 4
    doc.text(left, 110, "All prices in EUR and include 22% VAT. Parts subject to availability.", size=8, gray=0.3)
    doc.line(right - 170, 80, right, 80, 0.5)
    doc.text(right - 85, 68, "Body shop manager", size=8, align="centre", gray=0.3)
    doc.footer()
    return doc


def sidebar(spec: dict) -> Doc:
    """Shaded left column with workshop, reference and date; total box at the top; sections."""
    doc, shop, vehicle = Doc(), spec["workshop"], spec["vehicle"]
    column, left, right = 160, 182, PAGE_WIDTH - 40
    total = spec["stated_total_eur"]
    doc.rect(0, 0, column, PAGE_HEIGHT, fill=0.9, stroke=None)
    y = 800
    for line in simpleSplit(shop["name"], "Helvetica-Bold", 13, column - 36):
        doc.text(18, y, line, "Helvetica-Bold", 13)
        y -= 16
    y -= 4
    for line in simpleSplit(shop["address"], "Helvetica", 8.5, column - 36) + [shop["phone"], shop["vat_id"]]:
        doc.text(18, y, line, size=8.5, gray=0.25)
        y -= 11
    y = 640
    for label, value in [("ESTIMATE REF.", spec["reference"]), ("ISSUED", long_date(spec["estimate_date"])),
                         ("SERVICE ADVISOR", spec["advisor"]), ("CUSTOMER", spec["customer"])]:
        doc.text(18, y, label, "Helvetica-Bold", 7, gray=0.4)
        doc.text(18, y - 13, value, "Helvetica-Bold", 10)
        y -= 38

    doc.text(left, 790, "Repair estimate", "Helvetica-Bold", 22)
    doc.rect(right - 165, 735, 165, 46, fill=0.18, stroke=None)
    doc.text(right - 155, 765, "ESTIMATED TOTAL (VAT INCL.)", "Helvetica-Bold", 7, gray=1.0)
    doc.text(right - 10, 744, f"EUR {money_en(total)}", "Helvetica-Bold", 15, "right", gray=1.0)
    doc.text(left, 712, f"{vehicle['description']}  |  {vehicle['plate']}", "Helvetica-Bold", 9.5)
    doc.text(left, 699, f"VIN {vehicle['vin']}  |  {vehicle['mileage_km']:,} km", size=8.5, gray=0.25)
    if spec.get("damage_date_note"):
        doc.text(left, 686, f"Reported date of damage: {spec['damage_date_note']}", size=8.5, gray=0.25)

    y = 655
    overrides = spec.get("printed_section_subtotals", {})
    for section in section_order(spec["line_items"]):
        items = [item for item in spec["line_items"] if item["section"] == section]
        doc.text(left, y, section.upper(), "Helvetica-Bold", 8.5, gray=0.2)
        doc.line(left, y - 4, right, y - 4, 0.5, gray=0.5)
        y -= 18
        for item in items:
            doc.text(left + 8, y, item["description"], size=9.5)
            doc.text(right, y, money_en(item["amount_eur"]), size=9.5, align="right")
            y -= 15
        subtotal = Decimal(str(overrides[section])) if section in overrides else items_sum(items)
        doc.text(right - 80, y, f"Subtotal {section.lower()}", "Helvetica-Oblique", 8.5, "right", gray=0.3)
        doc.text(right, y, money_en(subtotal), "Helvetica-Oblique", 8.5, "right", gray=0.3)
        y -= 26
    doc.line(right - 200, y + 12, right, y + 12, 1.0)
    doc.text(right - 80, y - 2, "Total (VAT incl.)", "Helvetica-Bold", 10.5, "right")
    doc.text(right, y - 2, money_en(total), "Helvetica-Bold", 10.5, "right")
    doc.text(right, y - 16, f"VAT 22% included in total: {money_en(included_vat(total))}",
             size=8, align="right", gray=0.3)
    y -= 50
    if spec["notes"]:
        doc.text(left, y, "Workshop notes", "Helvetica-Bold", 9)
        y -= 13
        for note in spec["notes"]:
            y = doc.wrapped(left, y, note, right - left, size=8.5) - 4
    doc.text(left, 70, "Prices include 22% VAT. This estimate is valid for 30 days.", size=8, gray=0.3)
    doc.footer(left=left, right=right)
    return doc


DEALER_COLUMNS = {"code": 48, "desc": 96, "qty": 372, "unit": 378, "rate": 468, "net": PAGE_WIDTH - 44}
SECTION_TITLES = {"Parts": "A  PARTS", "Paint": "B  PAINT", "Labour": "C  LABOUR"}


DEALER_TABLE_BOTTOM = 120  # lowest baseline for an item row
DEALER_TOTALS_SPACE = 250  # totals, conditions and signatures must fit below the last item
DEALER_CONDITIONS = (
    "Conditions: This estimate is based on a visual inspection of the vehicle. Concealed damage found "
    "during the repair is quoted separately and only carried out after the customer's approval. Prices "
    "are net; VAT is added at 22%. Original manufacturer parts are used unless agreed otherwise. "
    "Estimate valid for 30 days. Storage after the repair is charged from the third working day."
)


def dealer_row_height(item: dict) -> int:
    return 23 if item.get("part_no") else 14


def dealer_version(doc: Doc, spec: dict, version: dict, first_page: bool, page_count: int) -> None:
    """One estimate version; pages break when the table is full, like dealer software does."""
    shop, vehicle, items = spec["workshop"], spec["vehicle"], version["line_items"]
    left, right = 44, PAGE_WIDTH - 44
    page = 1

    def header():
        doc.rect(0, 805, PAGE_WIDTH, 37, fill=0.22, stroke=None)
        doc.text(left, 819, shop["name"].upper(), "Helvetica-Bold", 12, gray=1.0)
        doc.text(right, 819, f"Page {page}/{page_count}", "Helvetica-Bold", 9, "right", gray=1.0)
        doc.text(left, 790, f"{shop['address']}  -  Tel. {shop['phone']}  -  {shop['vat_id']}", size=7.5, gray=0.3)
        doc.text(right, 788, f"ESTIMATE {spec['reference']}", "Helvetica-Bold", 10.5, "right")
        doc.text(right, 775, f"Revision {version['revision']}   Date {dotted(version['estimate_date'])}"
                             f"   Order {spec['order_no']}", size=8, align="right")

    def table_head(y):
        doc.line(left, y + 11, right, y + 11, 0.8)
        for key, label, align in [("code", "Code", "left"), ("desc", "Description", "left"),
                                  ("qty", "Qty", "right"), ("unit", "Unit", "left"),
                                  ("rate", "Rate", "right"), ("net", "Net EUR", "right")]:
            doc.text(DEALER_COLUMNS[key], y, label, "Helvetica-Bold", 8, align)
        doc.line(left, y - 5, right, y - 5, 0.4)
        return y - 18

    if not first_page:
        doc.new_page()
    header()
    y = 750
    if version.get("revision_note"):
        doc.rect(left, y - 12, right - left, 26, fill=0.93, stroke=0.0, width=0.8)
        doc.text(left + 8, y - 3, f"REVISION {version['revision']}", "Helvetica-Bold", 10)
        doc.text(left + 90, y - 3, version["revision_note"], size=8.5)
        y -= 34
    doc.rect(left, y - 64, 250, 70, stroke=0.5)
    doc.text(left + 6, y - 8, "Customer", "Helvetica-Bold", 8)
    doc.text(left + 6, y - 22, spec["customer"], size=9)
    doc.rect(left + 262, y - 64, right - left - 262, 70, stroke=0.5)
    doc.text(left + 268, y - 8, "Vehicle", "Helvetica-Bold", 8)
    for offset, value in enumerate([vehicle["description"], f"{vehicle['plate']}   VIN {vehicle['vin']}",
                                    f"Odometer {vehicle['mileage_km']:,} km"]):
        doc.text(left + 268, y - 22 - offset * 12, value, size=8.5)
    y -= 82
    if spec.get("damage_date_note"):
        doc.text(left, y, "Job description", "Helvetica-Bold", 8.5)
        y = doc.wrapped(left + 90, y, spec["damage_date_note"], right - left - 90, size=8.5) - 2
    for note in version["notes"]:
        doc.text(left, y, "Findings", "Helvetica-Bold", 8.5)
        y = doc.wrapped(left + 90, y, note, right - left - 90, size=8.5) - 2
    y = table_head(y - 14)

    running = Decimal("0")

    def next_page(y, with_table=True):
        nonlocal page
        doc.line(left, y + 6, right, y + 6, 0.4)
        doc.text(DEALER_COLUMNS["rate"], y - 6, "Carried forward (net)", "Helvetica-Oblique", 8, "right")
        doc.text(DEALER_COLUMNS["net"], y - 6, money_en(running), "Helvetica-Oblique", 8, "right")
        doc.footer(left=left, right=right)
        page += 1
        doc.new_page()
        header()
        y = table_head(750) if with_table else 750
        doc.text(DEALER_COLUMNS["rate"], y, "Brought forward (net)", "Helvetica-Oblique", 8, "right")
        doc.text(DEALER_COLUMNS["net"], y, money_en(running), "Helvetica-Oblique", 8, "right")
        return y - 16

    current = None
    for item in items:
        needed = dealer_row_height(item) + (14 if item["section"] != current else 0)
        if y - needed < DEALER_TABLE_BOTTOM:
            y = next_page(y)
        if item["section"] != current:
            current = item["section"]
            doc.text(left, y, SECTION_TITLES[current], "Helvetica-Bold", 8.5, gray=0.2)
            y -= 14
        doc.text(DEALER_COLUMNS["code"], y, item["code"], size=8)
        doc.text(DEALER_COLUMNS["desc"], y, item["description"], size=8.5)
        doc.text(DEALER_COLUMNS["qty"], y, quantity(item["qty"]), size=8.5, align="right")
        doc.text(DEALER_COLUMNS["unit"], y, item["unit"], size=8.5)
        doc.text(DEALER_COLUMNS["rate"], y, money_en(item["unit_price_eur"]), size=8.5, align="right")
        doc.text(DEALER_COLUMNS["net"], y, money_en(item["amount_eur"]), size=8.5, align="right")
        if item.get("part_no"):
            doc.text(DEALER_COLUMNS["desc"], y - 9, f"Part no. {item['part_no']}", size=7, gray=0.4)
        running += item["amount_eur"]
        y -= dealer_row_height(item)
    if y < DEALER_TOTALS_SPACE:
        y = next_page(y, with_table=False)

    net, vat = items_sum(items), added_vat(items)
    doc.line(left, y + 6, right, y + 6, 0.8)
    y -= 14
    for label, value, font in [("Net total", net, "Helvetica"), ("VAT 22%", vat, "Helvetica"),
                               ("TOTAL EUR", version["stated_total_eur"], "Helvetica-Bold")]:
        doc.text(DEALER_COLUMNS["rate"], y, label, font, 10 if font.endswith("Bold") else 9, "right")
        doc.text(DEALER_COLUMNS["net"], y, money_en(value), font, 10 if font.endswith("Bold") else 9, "right")
        y -= 15
    y -= 16
    doc.wrapped(left, y, DEALER_CONDITIONS, right - left, size=7.5, leading=9.5, gray=0.3)
    doc.line(left, 90, left + 160, 90, 0.5)
    doc.text(left, 79, "Service advisor", size=7.5, gray=0.3)
    doc.line(right - 160, 90, right, 90, 0.5)
    doc.text(right - 160, 79, "Customer signature", size=7.5, gray=0.3)
    doc.footer(left=left, right=right)


def dealer(spec: dict) -> Doc:
    """Dealer estimate. Superseded versions come first (chronological), the authoritative one last."""
    doc = Doc()
    versions = spec.get("superseded_versions", []) + [spec]
    for number, version in enumerate(versions):
        probe = Doc()  # first pass only counts the pages for "Page n/N"
        dealer_version(probe, spec, version, first_page=True, page_count=0)
        dealer_version(doc, spec, version, first_page=number == 0, page_count=len(probe.pages))
    return doc


def garage_form(spec: dict) -> Doc:
    """Small garage form: boxed grid, reference box top right, place and date at the bottom."""
    doc, shop, vehicle = Doc(), spec["workshop"], spec["vehicle"]
    left, right = 40, PAGE_WIDTH - 40
    doc.rect(left - 8, 40, right - left + 16, 770, stroke=0.0, width=1.2)
    doc.text(left, 780, shop["name"], "Helvetica-Bold", 17)
    doc.text(left, 765, "Car repairs - tyres - servicing", "Helvetica-Oblique", 9, gray=0.25)
    doc.text(left, 752, f"{shop['address']}, tel. {shop['phone']}", size=8.5, gray=0.25)
    doc.rect(right - 170, 742, 170, 52, stroke=0.0, width=1.0)
    doc.text(right - 85, 778, "PONUDBA / ESTIMATE", "Helvetica-Bold", 9.5, "centre")
    doc.text(right - 85, 755, f"No. {spec['reference']}", "Helvetica-Bold", 15, "centre")

    grid = [("Customer", spec["customer"]), ("Vehicle", vehicle["description"]),
            ("Reg. no.", vehicle["plate"]), ("Odometer", f"{vehicle['mileage_km']:,} km".replace(",", "."))]
    y = 700
    for row in range(2):
        for col in range(2):
            label, value = grid[row * 2 + col]
            x = left + col * (right - left) / 2
            doc.rect(x, y - 8, (right - left) / 2, 34, stroke=0.0, width=0.6)
            doc.text(x + 5, y + 15, label, size=7, gray=0.35)
            doc.text(x + 5, y, value, size=10)
        y -= 34
    if spec.get("damage_date_note"):
        doc.text(left, y - 4, f"Date of damage (per customer): {spec['damage_date_note']}", size=9)
        y -= 18

    y -= 18
    widths = {"desc": left, "qty": 360, "price": 445, "amount": right}
    doc.rect(left, y - 6, right - left, 20, fill=0.85, stroke=0.0, width=0.6)
    doc.text(left + 5, y, "Item", "Helvetica-Bold", 9)
    doc.text(widths["qty"] - 5, y, "Qty", "Helvetica-Bold", 9, "right")
    doc.text(widths["price"] - 5, y, "Price", "Helvetica-Bold", 9, "right")
    doc.text(right - 5, y, "Amount", "Helvetica-Bold", 9, "right")
    top = y + 14
    y -= 22
    for item in spec["line_items"]:
        doc.text(left + 5, y, item["description"], size=10)
        doc.text(widths["qty"] - 5, y, f"{quantity(item['qty'], True)} {item['unit']}", size=10, align="right")
        doc.text(widths["price"] - 5, y, money_eu(item["unit_price_eur"]), size=10, align="right")
        doc.text(right - 5, y, money_eu(item["amount_eur"]), size=10, align="right")
        doc.line(left, y - 7, right, y - 7, 0.4, gray=0.4)
        y -= 22
    for x in (left, widths["qty"], widths["price"], right):
        doc.line(x, top, x, y + 15, 0.6)

    total = spec["stated_total_eur"]
    y -= 12
    doc.rect(right - 210, y - 10, 210, 28, fill=0.92, stroke=0.0, width=1.0)
    doc.text(right - 200, y, "SKUPAJ / TOTAL EUR", "Helvetica-Bold", 10.5)
    doc.text(right - 8, y, money_eu(total), "Helvetica-Bold", 13, "right")
    doc.text(right - 8, y - 24, f"VAT 22% included: {money_eu(included_vat(total))}", size=8.5,
             align="right", gray=0.3)
    y -= 50
    for note in spec["notes"]:
        y = doc.wrapped(left, y, note, right - left, size=9) - 4

    town = shop["address"].split(", ")[-1].split(" ", 1)[1]
    doc.text(left, 150, f"{town}, {spaced(spec['estimate_date'])}", size=10)
    doc.line(right - 190, 120, right - 10, 120, 0.6)
    doc.text(right - 100, 108, "Signature", size=8, align="centre", gray=0.35)
    doc.path([(right - 170, 128), (right - 150, 146), (right - 138, 124), (right - 118, 142),
              (right - 104, 126), (right - 84, 136), (right - 60, 130)])
    doc.circle(left + 210, 122, 30)
    doc.text(left + 210, 126, shop["name"].split(" (")[0].upper(), "Helvetica-Bold", 6.5, "centre", gray=0.3)
    doc.text(left + 210, 115, town.upper(), size=6.5, align="centre", gray=0.3)
    doc.footer(left=left, right=right, y=52)
    return doc


def classic(spec: dict) -> bytes:
    """The original 30-case layout, rendered by the original generator."""
    estimate = {
        "workshop": spec["workshop"]["name"], "workshop_address": spec["workshop"]["address"],
        "reference": spec["reference"], "estimate_date": spec["estimate_date"],
        "vehicle": f"{spec['vehicle']['description']}, reg. {spec['vehicle']['plate']}",
        "printed_policy_id": None, "line_items": spec["line_items"],
        "stated_total_eur": spec["stated_total_eur"], "notes": spec["notes"],
    }
    return original.render_text_pdf(estimate)


LAYOUTS = {"letterhead": letterhead, "sidebar": sidebar, "dealer": dealer, "garage_form": garage_form}


def render(name: str, spec: dict) -> bytes:
    if spec["layout"] == "classic":
        if spec["render"] != "text":
            raise ValueError(f"{name}: the classic layout is only rendered as text")
        return classic(spec)
    doc = LAYOUTS[spec["layout"]](spec)
    if spec["render"] == "text":
        return render_text(doc)
    if spec["render"] == "scan":
        return render_scan(doc, seed=int(name.lstrip("CH")))
    raise ValueError(f"{name}: unknown render mode {spec['render']!r}")


# ------------------------------------------------------------------ entry points

def load_answer_key(path: Path = ANSWER_KEY) -> dict:
    return json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)


def generate(output_dir: Path = DEFAULT_OUTPUT, key_path: Path = ANSWER_KEY) -> dict[str, str]:
    """Write all challenge PDFs and return {relative file name: sha256}."""
    key = load_answer_key(key_path)
    written: dict[str, bytes] = {}
    history: dict[str, bytes] = {}
    for record in key["historical_documents"]:
        history[record["claim_id"]] = render(record["claim_id"], record["document"])
        written[f"history/{record['claim_id']}.pdf"] = history[record["claim_id"]]
    for claim in key["claims"]:
        spec = claim["document"]
        if spec["render"] == "copy":
            content = history[spec["copy_of"]]  # same bytes, so the SHA-256 hash is the historical one
        else:
            content = render(claim["claim_id"], spec)
        written[f"{claim['claim_id']}.pdf"] = content

    (output_dir / "history").mkdir(parents=True, exist_ok=True)
    for name, content in written.items():
        (output_dir / name).write_bytes(content)
    return {name: hashlib.sha256(content).hexdigest() for name, content in written.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT,
                        help="where to write the PDFs (default: data/challenge_estimates)")
    args = parser.parse_args()
    hashes = generate(args.output_dir)
    for name, digest in sorted(hashes.items()):
        print(f"{digest}  {name}")
    print(f"Wrote {len(hashes)} PDF files to {args.output_dir}")


if __name__ == "__main__":
    main()
