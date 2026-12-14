"""Generate the synthetic workshop repair estimate PDFs for the 30-case evaluation.

Run from the repository root:

    python -s scripts/generate_estimates.py

The content of every estimate comes from data/eval_dataset_30.json, so the
ground truth and the PDFs cannot drift apart. Output is byte-for-byte
reproducible (ReportLab invariant mode, fixed random seeds), which keeps the
SHA-256 hashes used for duplicate-estimate detection stable.

Variants (estimate.variant in the dataset):
  digital               normal text PDF, line items add up to the stated total
  missing_total         text PDF without any stated total
  total_mismatch        text PDF whose stated total differs from the item sum
  scanned               image-only PDF (no text layer, needs OCR)
  corrupted             bytes that start like a PDF but cannot be parsed
  duplicate_of_history  exact copy of a historical estimate file
"""

import argparse
import hashlib
import io
import json
import random
from decimal import Decimal
from pathlib import Path

import reportlab
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "data" / "eval_dataset_30.json"
DEFAULT_OUTPUT = ROOT / "data" / "estimates"

PAGE_WIDTH, PAGE_HEIGHT = A4  # points (1/72 inch)
LEFT, RIGHT = 56, PAGE_WIDTH - 56
FOOTER = ("Synthetic test document for the AIS Group 9 university project "
          "(University of Ljubljana, FRI). Not a real repair estimate.")

# Scanned variant: resolution and a small rotation so the page looks scanned
# while staying easy to read for OCR.
SCAN_DPI = 150
SCAN_ROTATION_DEGREES = 0.4
SCAN_JPEG_QUALITY = 80
FONT_DIR = Path(reportlab.__file__).parent / "fonts"  # Bitstream Vera, shipped with ReportLab


def load_dataset(path: Path = DATASET) -> dict:
    # Decimal keeps money exact (no float rounding).
    return json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)


def money(amount: Decimal) -> str:
    return f"{amount:,.2f}"


def layout(estimate: dict) -> list[tuple]:
    """Describe the page as simple drawing operations shared by both renderers.

    ("text", x, y, string, bold, size, align) with align "left" or "right"
    ("line", x1, y1, x2, y2)
    Coordinates are PDF points measured from the bottom-left corner.
    """
    ops = []
    y = PAGE_HEIGHT - 70

    def text(x, string, bold=False, size=10, align="left"):
        ops.append(("text", x, y, string, bold, size, align))

    text(LEFT, estimate["workshop"], bold=True, size=16)
    y -= 16
    text(LEFT, estimate["workshop_address"], size=9)
    y -= 34
    text(LEFT, "REPAIR ESTIMATE", bold=True, size=14)
    y -= 26

    details = [("Estimate no.:", estimate["reference"]),
               ("Estimate date:", estimate["estimate_date"]),
               ("Vehicle:", estimate["vehicle"])]
    if estimate.get("printed_policy_id"):
        details.append(("Insurance policy no.:", estimate["printed_policy_id"]))
    for label, value in details:
        text(LEFT, label, bold=True)
        text(LEFT + 120, value)
        y -= 16

    y -= 14
    text(LEFT, "No.", bold=True)
    text(LEFT + 40, "Description", bold=True)
    text(RIGHT, "Amount (EUR)", bold=True, align="right")
    y -= 6
    ops.append(("line", LEFT, y, RIGHT, y))
    y -= 16
    for number, item in enumerate(estimate["line_items"], start=1):
        text(LEFT, f"{number}.")
        text(LEFT + 40, item["description"])
        text(RIGHT, money(item["amount_eur"]), align="right")
        y -= 18
    ops.append(("line", LEFT, y + 10, RIGHT, y + 10))
    y -= 8

    if estimate["stated_total_eur"] is not None:
        text(LEFT + 40, "TOTAL (EUR)", bold=True, size=11)
        text(RIGHT, money(estimate["stated_total_eur"]), bold=True, size=11, align="right")
        y -= 18
    text(LEFT + 40, "All amounts are in EUR and include VAT. No discount applied.", size=9)
    y -= 30

    for note in estimate["notes"]:
        text(LEFT, "Notes:", bold=True)
        y -= 15
        for line in simpleSplit(note, "Helvetica", 10, RIGHT - LEFT):
            text(LEFT, line)
            y -= 14
        y -= 10

    y = 50
    for line in simpleSplit(FOOTER, "Helvetica-Oblique", 8, RIGHT - LEFT):
        ops.append(("text", LEFT, y, line, False, 8, "left"))
        y -= 11
    return ops


def render_text_pdf(estimate: dict) -> bytes:
    buffer = io.BytesIO()
    # invariant=1 removes timestamps and random IDs so the bytes are reproducible.
    pdf = canvas.Canvas(buffer, pagesize=A4, invariant=1)
    pdf.setTitle(f"Repair estimate {estimate['reference']}")
    pdf.setAuthor("AIS Group 9 synthetic test data")
    for op in layout(estimate):
        if op[0] == "line":
            pdf.line(*op[1:])
            continue
        _, x, y, string, bold, size, align = op
        pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        (pdf.drawRightString if align == "right" else pdf.drawString)(x, y, string)
    pdf.save()
    return buffer.getvalue()


def render_scanned_pdf(estimate: dict) -> bytes:
    """Draw the estimate as a greyscale picture and wrap it in a PDF without any text layer."""
    scale = SCAN_DPI / 72
    image = Image.new("L", (round(PAGE_WIDTH * scale), round(PAGE_HEIGHT * scale)), 255)
    draw = ImageDraw.Draw(image)
    fonts = {}
    for op in layout(estimate):
        if op[0] == "line":
            x1, y1, x2, y2 = op[1:]
            draw.line([(x1 * scale, (PAGE_HEIGHT - y1) * scale),
                       (x2 * scale, (PAGE_HEIGHT - y2) * scale)], fill=40, width=2)
            continue
        _, x, y, string, bold, size, align = op
        key = (bold, size)
        if key not in fonts:
            fonts[key] = ImageFont.truetype(str(FONT_DIR / ("VeraBd.ttf" if bold else "Vera.ttf")),
                                            round(size * scale))
        draw.text((x * scale, (PAGE_HEIGHT - y) * scale), string, fill=25, font=fonts[key],
                  anchor="rs" if align == "right" else "ls")
    image = image.rotate(SCAN_ROTATION_DEGREES, resample=Image.Resampling.BICUBIC, fillcolor=255)
    image = image.filter(ImageFilter.GaussianBlur(0.5))

    jpeg = io.BytesIO()
    image.save(jpeg, format="JPEG", quality=SCAN_JPEG_QUALITY)
    jpeg.seek(0)
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4, invariant=1)
    pdf.setTitle("Scanned document")
    pdf.drawImage(ImageReader(jpeg), 0, 0, width=PAGE_WIDTH, height=PAGE_HEIGHT)
    pdf.save()
    return buffer.getvalue()


def render_corrupted_pdf(claim_id: str) -> bytes:
    """A PDF header followed by random bytes: no objects, no xref table, no %%EOF."""
    seed = int(claim_id.lstrip("CH"))
    return b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n" + random.Random(seed).randbytes(4096)


def render(claim_id: str, estimate: dict) -> bytes:
    variant = estimate["variant"]
    if variant in ("digital", "missing_total", "total_mismatch"):
        return render_text_pdf(estimate)
    if variant == "scanned":
        return render_scanned_pdf(estimate)
    if variant == "corrupted":
        return render_corrupted_pdf(claim_id)
    raise ValueError(f"{claim_id}: unknown estimate variant {variant!r}")


def generate(output_dir: Path = DEFAULT_OUTPUT, dataset_path: Path = DATASET) -> dict[str, str]:
    """Write all estimate PDFs and return {relative file name: sha256}."""
    data = load_dataset(dataset_path)
    history_dir = output_dir / "history"
    history_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, bytes] = {}

    history_bytes = {}
    for record in data["historical_claims"]:
        history_bytes[record["claim_id"]] = render(record["claim_id"], record["estimate"])
        written[f"history/{record['claim_id']}.pdf"] = history_bytes[record["claim_id"]]

    for claim in data["claims"]:
        estimate = claim["estimate"]
        if estimate["variant"] == "duplicate_of_history":
            # Copy the bytes, so the SHA-256 hash is exactly the historical one.
            content = history_bytes[estimate["duplicate_of"]]
        else:
            content = render(claim["claim_id"], estimate)
        written[f"{claim['claim_id']}.pdf"] = content

    for name, content in written.items():
        (output_dir / name).write_bytes(content)
    return {name: hashlib.sha256(content).hexdigest() for name, content in written.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT,
                        help="where to write the PDFs (default: data/estimates)")
    args = parser.parse_args()
    hashes = generate(args.output_dir)
    for name, digest in sorted(hashes.items()):
        print(f"{digest}  {name}")
    print(f"Wrote {len(hashes)} PDF files to {args.output_dir}")


if __name__ == "__main__":
    main()
