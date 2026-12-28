"""Calculates totals and draws the PDF. AI never does the maths."""
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, Spacer, Image

SECTIONS = ["info", "parties", "payment", "items", "totals", "terms"]
COLOURS = {"blue": "#3973c6", "green": "#1e7a4f", "maroon": "#8b2442", "grey": "#4a5563", "orange": "#e8590c"}
DEFAULT = {"colour": "blue", "compact": False, "highlight_delivery": False,
           "large_supplier": False, "order": SECTIONS}

def validate(raw):
    """Accept only approved layout options from the AI."""
    raw = raw if isinstance(raw, dict) else {}
    spec = dict(DEFAULT)
    if raw.get("colour") in list(COLOURS):
        spec["colour"] = raw["colour"]
    for key in ("compact", "highlight_delivery", "large_supplier"):
        if isinstance(raw.get(key), bool):
            spec[key] = raw[key]
    wanted = raw.get("order") if isinstance(raw.get("order"), list) else []
    order = list(dict.fromkeys(s for s in wanted if s in SECTIONS))
    spec["order"] = order + [s for s in SECTIONS if s not in order]
    return spec

def D(x):
    return Decimal(str(x))

def money(x):
    return x.quantize(Decimal("0.01"), ROUND_HALF_UP)

def totals(items, discount):
    amounts = [money(D(i["Qty"]) * D(i["Rate"]) * (1 + D(i["Tax %"]) / 100)) for i in items]
    total = sum(amounts, Decimal("0"))
    disc = min(money(D(discount)), total)
    return amounts, total, disc, total - disc

def make_pdf(po, items, spec, logo=None):
    accent = colors.HexColor(COLOURS[spec["colour"]])
    pale = colors.HexColor("#edf4fe")
    size, gap = (7.5, 4) if spec["compact"] else (8.5, 10)
    body = ParagraphStyle("b", fontName="Helvetica", fontSize=size, leading=size * 1.4)
    centre = ParagraphStyle("c", parent=body, alignment=1)
    right = ParagraphStyle("r", parent=body, alignment=2)
    white = ParagraphStyle("w", parent=body, fontName="Helvetica-Bold", textColor=colors.white)
    big = ParagraphStyle("g", parent=body, fontSize=size + 2.5, leading=(size + 2.5) * 1.35)
    title = ParagraphStyle("t", parent=centre, fontSize=15, leading=20, textColor=colors.grey)
    def P(text, style=body):
        return Paragraph(escape(str(text)).replace("\n", "<br/>"), style)
    def L(label, value, style=body):
        return Paragraph(f"<b>{label}:</b> {escape(str(value)).replace(chr(10), '<br/>')}", style)
    width = A4[0] - 60

    def table(rows, widths, extra=(), **kw):
        t = Table(rows, colWidths=[width * w for w in widths], **kw)
        t.setStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), *extra])
        return t

    amounts, total, disc, grand = totals(items, po["discount"])
    bar = ("BACKGROUND", (0, 0), (-1, 0), accent)
    line = colors.HexColor("#d5d9e0")
    sup = big if spec["large_supplier"] else body
    heads = ["S.No", "Code", "Product name", "HSN", "Qty", "Unit", "Rate", "Tax", "Amount"]
    rows = [[P(h, white) for h in heads]]
    for n, (i, a) in enumerate(zip(items, amounts), 1):
        rows.append([P(n), P(i["Code"]), P(i["Product"]), P(i["HSN"]), P(f'{i["Qty"]:g}'), P(i["Unit"]),
                     P(f'{i["Rate"]:,.2f}', right), P(f'{i["Tax %"]:g}%'), P(f"{a:,.2f}", right)])
    blocks = {
        "info": table([[[L("Supplier name", po["supplier"], sup), L("Address", po["address"], sup),
                         L("GSTIN", po["gstin"]), L("Contact", po["contact"]), L("Email", po["email"])],
                        [L("Supplier code", po["code"]), L("PO no", po["number"]),
                         L("PO date", po["date"]), L("PO expiry", f'{po["expiry"]} days')]]], [.6, .4],
                      [("BACKGROUND", (0, 0), (-1, -1), pale), ("TOPPADDING", (0, 0), (-1, -1), 10),
                       ("BOTTOMPADDING", (0, 0), (-1, -1), 10)]),
        "parties": table([[P("Bill To:", white), P("Ship To:", white)],
                          [P(po["bill"]), P(po["ship"])]], [.5, .5], [bar]),
        "payment": table([[L("Delivery date", po["delivery"]), L("Payment terms", po["terms"])]], [.5, .5],
                         [("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fff2b3"))]
                         if spec["highlight_delivery"] else [("LINEABOVE", (0, 0), (-1, 0), .5, line)]),
        "items": table(rows, [.07, .09, .23, .11, .07, .07, .12, .07, .17], repeatRows=1,
                       extra=[bar, ("GRID", (0, 0), (-1, -1), .4, line)]),
        "totals": table([["", P("Total"), P(f"{total:,.2f}", right)],
                         ["", P("Discount"), P(f"{disc:,.2f}", right)],
                         ["", P("Grand total (INR)", big), P(f"{grand:,.2f}", big)]], [.53, .27, .2],
                        [("GRID", (1, 0), (-1, -1), .4, line)]),
        "terms": table([[[P("Terms and conditions:"), P(po["conditions"])],
                         [P(f'For {po["company"]}', centre), Spacer(1, 40),
                          P("Authorised signatory", centre)]]], [.66, .34],
                       [("BACKGROUND", (0, 0), (0, 0), pale), ("BOX", (1, 0), (1, 0), .5, accent)]),
    }
    story = [P("P U R C H A S E   O R D E R", title), Spacer(1, 8)]
    if logo:
        w, h = ImageReader(BytesIO(logo)).getSize()
        k = min(150 / w, 55 / h)
        story.append(Image(BytesIO(logo), w * k, h * k))
    story += [P(po["company"], ParagraphStyle("n", parent=title, textColor=accent)),
              P(po["company_address"], centre)]
    for name in spec["order"]:
        story += [Spacer(1, gap), blocks[name]]
    story += [Spacer(1, gap), P(f'Send any communication to {po["company_email"]}')]
    out = BytesIO()
    SimpleDocTemplate(out, pagesize=A4, leftMargin=30, rightMargin=30, topMargin=30,
                      title=f'PO {po["number"]}').build(story)
    return out.getvalue()
