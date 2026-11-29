"""Regenerate the editable architecture and matching SVG/PNG exports.

Run from the repository root: python docs/render_architecture.py
For PNG export, install Pillow with: python -m pip install Pillow
Diagram coordinates are shared by all formats.
"""

from pathlib import Path
import math
import xml.etree.ElementTree as ET

OUT = Path(__file__).resolve().parent
WIDTH, HEIGHT = 900, 1152
NAVY = "#17324D"
TEXT = "#243B50"
MUTED = "#53677B"
BORDER = "#A4B2C0"
PLANNED = "#F4F6F9"
TEAL = "#147A73"
TEAL_FILL = "#EDF8F5"
BLUE = "#386A9A"
PURPLE = "#7255A1"
ORANGE = "#A86013"
elements = []


def box(x, y, w, h, fill=PLANNED, stroke=BORDER, dashed=True):
    elements.append(dict(kind="box", x=x, y=y, w=w, h=h, fill=fill,
                         stroke=stroke, dashed=dashed))


def text(x, y, value, size=18, bold=False, color=TEXT, align="center", rotate=0):
    elements.append(dict(kind="text", x=x, y=y, value=value, size=size,
                         bold=bold, color=color, align=align, rotate=rotate))


def arrow(points, color=BLUE, dashed=False, both=False):
    elements.append(dict(kind="arrow", points=points, color=color,
                         dashed=dashed, both=both))


# Draw connections first so all labels and nodes remain in the foreground.
arrow([(202, 174), (202, 218)])
arrow([(698, 174), (698, 218)], both=True)
arrow([(450, 310), (450, 350)], NAVY, dashed=True, both=True)
arrow([(450, 412), (450, 472)], NAVY, dashed=True, both=True)
arrow([(410, 626), (410, 674)], PURPLE, both=True)
arrow([(410, 752), (410, 809)], BLUE, both=True)
arrow([(838, 412), (838, 809)], ORANGE)
arrow([(450, 949), (450, 987)], TEAL, both=True)

text(32, 25, "Car insurance claims: system architecture", 25, True, NAVY, "left")
text(32, 56, "Implemented policy checks and PDF retrieval; remaining workflow planned", 18,
     color=MUTED, align="left")
box(32, 78, 20, 13, TEAL_FILL, TEAL, False)
text(61, 85, "Implemented components", 16, color=MUTED, align="left")
box(392, 78, 20, 13)
text(421, 85, "Planned functionality / integration", 16, color=MUTED, align="left")

box(32, 112, 340, 62)
text(202, 134, "Customer", 20, True)
text(202, 157, "Simple claim submission form", 17, color=MUTED)
box(528, 112, 340, 62)
text(698, 134, "Human adjuster", 20, True)
text(698, 157, "Review through Camunda Tasklist", 17, color=MUTED)
text(273, 196, "submit claim", 16, color=BLUE)
text(762, 196, "review tasks", 16, color=BLUE)

box(32, 218, 836, 92)
text(450, 241, "Camunda 8 owns process state and execution order", 21, True)
for x, w, label in [(48, 194, "BPMN processes"), (252, 194, "DMN decisions"),
                    (456, 194, "Tasklist: human tasks"), (660, 192, "Operate: monitoring")]:
    box(x, 266, w, 27, "#FFFFFF", BORDER, False)
    text(x + w / 2, 280, label, 16)
text(537, 330, "jobs / retries", 16, color=NAVY)

box(32, 350, 836, 62)
text(450, 372, "Job workers / REST adapter", 20, True)
text(450, 395, "Deterministic calls and structured agent results", 17, color=MUTED)
text(576, 442, "jobs / structured results", 16, color=NAVY)

box(32, 472, 756, 154)
text(410, 494, "Intake implemented; Assessment / Risk planned", 20, True)
text(410, 518, "No business writes, payment approval or workflow control", 16, color=MUTED)
for x, title, detail in [(48, "Intake", "Coverage / exclusions: RAG"),
                          (294, "Assessment", "Repair estimate PDF / OCR"),
                          (540, "Risk", "Claim history / fraud signals")]:
    current = title == "Intake"
    box(x, 539, 232, 69, TEAL_FILL if current else "#FFFFFF",
        TEAL if current else BORDER, not current)
    text(x + 116, 561, title + " Agent", 19, True)
    text(x + 116, 587, detail, 16, color=MUTED)
text(484, 650, "MCP tools", 16, color=PURPLE)

box(96, 674, 628, 78, TEAL_FILL, TEAL, False)
text(410, 691, "Read-only MCP / Streamable HTTP :8000", 20, True)
text(410, 715, "get_policy_details / search_policy_terms", 17, color=MUTED)
text(410, 739, "Terms PDF + in-memory 768-dimension embeddings", 15, color=MUTED)
text(431, 781, "REST: policy metadata", 16, color=BLUE, align="left")
text(875, 612, "Direct REST: policy checks / simulated payment / notification", 17,
     True, ORANGE, rotate=-90)

box(32, 809, 836, 140, TEAL_FILL, TEAL, False)
text(450, 832, "One FastAPI modular monolith", 22, True)
text(450, 857, "One backend application / REST :8001", 17, color=MUTED)
for i, name in enumerate(["policy", "claims", "documents", "payment", "notification"]):
    x = 48 + i * 163
    current = name == "policy"
    box(x, 878, 152, 54, "#FFFFFF", TEAL if current else BORDER, not current)
    text(x + 76, 895, name, 18, True)
    text(x + 76, 917, "implemented" if current else "planned", 15, color=MUTED)
text(526, 968, "SQL / Psycopg", 16, color=TEAL)

box(32, 987, 836, 96, TEAL_FILL, TEAL, False)
text(450, 1011, "One PostgreSQL 16 database + pgvector", 22, True)
text(450, 1037, "Schemas: policy / claims / documents / payment / notification", 18)
text(450, 1063, "Policy records stored here; retrieval index lives in MCP", 16,
     color=MUTED)
text(32, 1109, "PDF retrieval implemented; claims/documents and payment/notification APIs planned.",
     16, color=MUTED, align="left")
text(32, 1134, "MCP read-only annotations are metadata; production authorization is outside this milestone.",
     16, color=MUTED, align="left")


def svg_export():
    ns = "http://www.w3.org/2000/svg"
    ET.register_namespace("", ns)
    root = ET.Element("{%s}svg" % ns, width=str(WIDTH), height=str(HEIGHT),
                      viewBox="0 0 %s %s" % (WIDTH, HEIGHT), role="img")
    ET.SubElement(root, "title").text = "Car insurance claims: system architecture"
    ET.SubElement(root, "desc").text = (
        "Camunda workers coordinate three bounded agents through jobs and call one FastAPI "
        "backend directly. Intake uses read-only MCP for policy metadata and PDF article retrieval; "
        "Assessment and Risk remain planned. PDF embeddings are cached in MCP memory. Planned payment "
        "and notification calls bypass MCP. PostgreSQL contains five schemas. Teal marks implemented components.")
    ET.SubElement(root, "rect", width=str(WIDTH), height=str(HEIGHT), fill="white")
    defs = ET.SubElement(root, "defs")
    for color in [NAVY, BLUE, PURPLE, ORANGE, TEAL]:
        marker = ET.SubElement(defs, "marker", id="a" + color[1:], viewBox="0 0 10 10",
                               refX="9", refY="5", markerWidth="7", markerHeight="7",
                               orient="auto-start-reverse", markerUnits="userSpaceOnUse")
        ET.SubElement(marker, "path", d="M 0 0 L 10 5 L 0 10 Z", fill=color)
    for e in elements:
        if e["kind"] == "box":
            attrs = {k: str(e[k]) for k in ["x", "y", "w", "h"]}
            attrs["width"], attrs["height"] = attrs.pop("w"), attrs.pop("h")
            attrs.update(rx="8", fill=e["fill"], stroke=e["stroke"], **{"stroke-width": "1.7"})
            if e["dashed"]:
                attrs["stroke-dasharray"] = "6 4"
            ET.SubElement(root, "rect", attrs)
        elif e["kind"] == "text":
            attrs = dict(x=str(e["x"]), y=str(e["y"] + e["size"] * .35),
                         fill=e["color"])
            attrs.update({"font-family": "Arial, Helvetica, sans-serif",
                          "font-size": str(e["size"]),
                          "font-weight": "700" if e["bold"] else "400",
                          "text-anchor": "start" if e["align"] == "left" else "middle"})
            if e["rotate"]:
                attrs["transform"] = "rotate(%s %s %s)" % (e["rotate"], e["x"], e["y"])
            ET.SubElement(root, "text", attrs).text = e["value"]
        else:
            attrs = dict(points=" ".join("%s,%s" % p for p in e["points"]),
                         fill="none", stroke=e["color"])
            attrs.update({"stroke-width": "2", "marker-end": "url(#a%s)" % e["color"][1:]})
            if e["both"]:
                attrs["marker-start"] = "url(#a%s)" % e["color"][1:]
            if e["dashed"]:
                attrs["stroke-dasharray"] = "7 4"
            ET.SubElement(root, "polyline", attrs)
    ET.ElementTree(root).write(OUT / "architecture.svg", encoding="utf-8", xml_declaration=True)


def drawio_export():
    root = ET.Element("mxfile", host="app.diagrams.net", type="device")
    diagram = ET.SubElement(root, "diagram", name="System architecture", id="architecture")
    model = ET.SubElement(diagram, "mxGraphModel", dx=str(WIDTH), dy=str(HEIGHT), grid="1",
                          gridSize="10", page="1", pageScale="1", pageWidth=str(WIDTH),
                          pageHeight=str(HEIGHT), math="0", shadow="0")
    graph = ET.SubElement(model, "root")
    ET.SubElement(graph, "mxCell", id="0")
    ET.SubElement(graph, "mxCell", id="1", parent="0")
    for i, e in enumerate(elements, 2):
        if e["kind"] == "box":
            style = ("rounded=1;whiteSpace=wrap;html=0;arcSize=10;fillColor=%s;"
                     "strokeColor=%s;strokeWidth=1.7;dashed=%s;") % (
                         e["fill"], e["stroke"], int(e["dashed"]))
            cell = ET.SubElement(graph, "mxCell", id=str(i), value="", style=style,
                                 vertex="1", parent="1")
            ET.SubElement(cell, "mxGeometry", x=str(e["x"]), y=str(e["y"]),
                          width=str(e["w"]), height=str(e["h"]), **{"as": "geometry"})
        elif e["kind"] == "text":
            w = WIDTH - e["x"] - 15 if e["align"] == "left" else min(850, len(e["value"]) * e["size"] * .58 + 12)
            x = e["x"] if e["align"] == "left" else e["x"] - w / 2
            style = ("text;html=0;strokeColor=none;fillColor=none;align=%s;verticalAlign=middle;"
                     "whiteSpace=nowrap;overflow=visible;fontFamily=Arial;fontSize=%s;"
                     "fontStyle=%s;fontColor=%s;rotation=%s;spacing=0;") % (
                         e["align"], e["size"], int(e["bold"]), e["color"], e["rotate"])
            cell = ET.SubElement(graph, "mxCell", id=str(i), value=e["value"], style=style,
                                 vertex="1", parent="1")
            ET.SubElement(cell, "mxGeometry", x=str(x), y=str(e["y"] - e["size"]),
                          width=str(w), height=str(e["size"] * 2), **{"as": "geometry"})
        else:
            style = ("edgeStyle=none;html=0;strokeWidth=2;strokeColor=%s;dashed=%s;"
                     "endArrow=block;endFill=1;startArrow=%s;startFill=1;") % (
                         e["color"], int(e["dashed"]), "block" if e["both"] else "none")
            cell = ET.SubElement(graph, "mxCell", id=str(i), value="", style=style,
                                 edge="1", parent="1")
            geom = ET.SubElement(cell, "mxGeometry", relative="1", **{"as": "geometry"})
            for point, point_type in [(e["points"][0], "sourcePoint"), (e["points"][-1], "targetPoint")]:
                ET.SubElement(geom, "mxPoint", x=str(point[0]), y=str(point[1]), **{"as": point_type})
    ET.ElementTree(root).write(OUT / "architecture.drawio", encoding="utf-8", xml_declaration=True)


def png_export():
    from PIL import Image, ImageDraw, ImageFont

    scale = 2
    im = Image.new("RGB", (WIDTH * scale, HEIGHT * scale), "white")
    d = ImageDraw.Draw(im)
    font_dir = Path("C:/Windows/Fonts")
    if font_dir.exists():
        regular, bold = font_dir / "arial.ttf", font_dir / "arialbd.ttf"
    else:
        regular, bold = "DejaVuSans.ttf", "DejaVuSans-Bold.ttf"

    def segment(a, b, color, width=3, dash=False):
        if not dash:
            d.line([tuple(v * scale for v in a), tuple(v * scale for v in b)], fill=color, width=width)
            return
        length = math.dist(a, b)
        for offset in range(0, int(length), 11):
            end = min(offset + 7, length)
            p = [a[j] + (b[j] - a[j]) * offset / length for j in range(2)]
            q = [a[j] + (b[j] - a[j]) * end / length for j in range(2)]
            d.line([tuple(v * scale for v in p), tuple(v * scale for v in q)], fill=color, width=width)

    def head(a, b, color):
        angle = math.atan2(b[1] - a[1], b[0] - a[0])
        pts = [b, (b[0] - 8 * math.cos(angle - .5), b[1] - 8 * math.sin(angle - .5)),
               (b[0] - 8 * math.cos(angle + .5), b[1] - 8 * math.sin(angle + .5))]
        d.polygon([tuple(v * scale for v in p) for p in pts], fill=color)

    for e in elements:
        if e["kind"] == "box":
            x, y, w, h = [e[k] for k in ["x", "y", "w", "h"]]
            bounds = (x * scale, y * scale, (x + w) * scale, (y + h) * scale)
            d.rounded_rectangle(bounds, 8 * scale, fill=e["fill"],
                                outline=None if e["dashed"] else e["stroke"], width=3)
            if e["dashed"]:
                # Short corner segments keep the dashed border consistent across exports.
                for a, b in [((x+8, y), (x+w-8, y)), ((x+8, y+h), (x+w-8, y+h)),
                             ((x, y+8), (x, y+h-8)), ((x+w, y+8), (x+w, y+h-8))]:
                    segment(a, b, e["stroke"], dash=True)
                for corner, angles in [((x, y, x+16, y+16), (180, 270)),
                                       ((x+w-16, y, x+w, y+16), (270, 360)),
                                       ((x, y+h-16, x+16, y+h), (90, 180)),
                                       ((x+w-16, y+h-16, x+w, y+h), (0, 90))]:
                    d.arc(tuple(v * scale for v in corner), *angles, fill=e["stroke"], width=3)
        elif e["kind"] == "arrow":
            for a, b in zip(e["points"], e["points"][1:]):
                segment(a, b, e["color"], 4, e["dashed"])
            head(e["points"][-2], e["points"][-1], e["color"])
            if e["both"]:
                head(e["points"][1], e["points"][0], e["color"])
        else:
            f = ImageFont.truetype(str(bold if e["bold"] else regular), e["size"] * scale)
            if e["rotate"]:
                bounds = d.textbbox((0, 0), e["value"], font=f)
                layer = Image.new("RGBA", (bounds[2] + 8, e["size"] * scale * 2), (255,255,255,0))
                ld = ImageDraw.Draw(layer)
                ld.text((layer.width/2, layer.height/2), e["value"], font=f,
                        fill=e["color"], anchor="mm")
                layer = layer.rotate(-e["rotate"], expand=True)
                im.paste(layer, (int(e["x"]*scale-layer.width/2),
                                 int(e["y"]*scale-layer.height/2)), layer)
            else:
                d.text((e["x"] * scale, e["y"] * scale), e["value"], font=f,
                       fill=e["color"], anchor="lm" if e["align"] == "left" else "mm")
    im.save(OUT / "architecture.png", dpi=(300, 300))


if __name__ == "__main__":
    svg_export()
    drawio_export()
    png_export()
    print("Generated architecture.drawio, architecture.svg and architecture.png")
