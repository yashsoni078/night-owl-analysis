"""Build a local submission report PDF from the generated analysis outputs.

Requires the already-installed bundled reportlab and pypdf. The first page is
the independently inspected CFO memo; the remaining sections are sourced from
M1, M2, M3, M4, and M7. Does not write to raw inputs or access the network.
"""
from pathlib import Path
import html
import io
import re

from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, KeepTogether, NextPageTemplate,
                                PageBreak, PageTemplate, Paragraph, Spacer, Table,
                                TableStyle)

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "outputs"
FONT_DIR = Path("C:/Windows/Fonts")
pdfmetrics.registerFont(TTFont("LocalArial", str(FONT_DIR / "arial.ttf")))
pdfmetrics.registerFont(TTFont("LocalArialBold", str(FONT_DIR / "arialbd.ttf")))
pdfmetrics.registerFontFamily("LocalArial", normal="LocalArial", bold="LocalArialBold", italic="LocalArial", boldItalic="LocalArialBold")

styles = getSampleStyleSheet()
body = ParagraphStyle("reportbody", parent=styles["BodyText"], fontName="LocalArial", fontSize=9, leading=12.6, spaceAfter=4, wordWrap="CJK")
small = ParagraphStyle("reportsmall", parent=body, fontSize=8.2, leading=11.3, spaceAfter=3)
head = ParagraphStyle("reportheading", parent=styles["Heading1"], fontName="LocalArialBold", fontSize=15, leading=19, spaceAfter=8, keepWithNext=True, textColor=colors.HexColor("#193153"))
subhead = ParagraphStyle("reportsubheading", parent=styles["Heading2"], fontName="LocalArialBold", fontSize=11, leading=14, spaceBefore=5, spaceAfter=5, keepWithNext=True)
line = ParagraphStyle("reportline", parent=small, leftIndent=8, firstLineIndent=-8)

def plain(value):
    value = re.sub(r"<br\s*/?>", " ", value, flags=re.I)
    value = re.sub(r"</?code>", "", value, flags=re.I)
    value = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", value)
    value = value.replace("**", "").replace("`", "").replace("\\|", "|")
    return html.unescape(value).strip()

def para(value, style=body):
    return Paragraph(html.escape(plain(value)), style)

def make_section(name, title):
    text = (OUT / name).read_text(encoding="utf-8")
    if name == "M4_experiment.md":
        text = text.replace("| Conversion (≥1 night order) | 21.5% | 21.2% | 0.4% | [-0.4%, 1.1%] |", "| Conversion (≥1 night order) | 21.5% | 21.2% | 0.4 percentage points | [-0.4, 1.1] percentage points |")
        text = text.replace("p-values are two-sided.", "p-values are two-sided and unadjusted for multiple comparisons; interpret all comparisons as exploratory.")
    lines = text.splitlines()
    result = [Paragraph(html.escape(title), head)]
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s or s.startswith("# "):
            i += 1
            continue
        if s.startswith("## "):
            result.append(para(s[3:], subhead)); i += 1; continue
        if s.startswith("| ") and i+1 < len(lines) and re.match(r"^\|\s*[-:]+", lines[i+1].strip()):
            headers = [plain(c) for c in s.strip("|").split("|")]
            i += 2
            records = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                raw = lines[i].strip().strip("|")
                cells = re.split(r"(?<!\\)\|", raw)
                if len(cells) != len(headers):
                    raise ValueError(f"Unexpected table shape in {name}: {len(cells)} vs {len(headers)}")
                records.append([plain(c) for c in cells]); i += 1
            for row in records:
                # Each record is a compact two-column native table, so long SQL
                # wraps legibly instead of being clipped in a wide landscape grid.
                rows = [[para(h, small), para(v, small)] for h, v in zip(headers, row)]
                card = Table(rows, colWidths=[40*mm, 137*mm], hAlign="LEFT", repeatRows=0, splitByRow=1)
                card.setStyle(TableStyle([
                    ("VALIGN", (0,0), (-1,-1), "TOP"),
                    ("BACKGROUND", (0,0), (0,-1), colors.HexColor("#f2f5f9")),
                    ("LINEBELOW", (0,-1), (-1,-1), .35, colors.HexColor("#b7c4d2")),
                    ("LEFTPADDING", (0,0), (-1,-1), 4), ("RIGHTPADDING", (0,0), (-1,-1), 4),
                    ("TOPPADDING", (0,0), (-1,-1), 2), ("BOTTOMPADDING", (0,0), (-1,-1), 2),
                ]))
                result.append(KeepTogether([card, Spacer(1, 4*mm)]))
            continue
        if s.startswith("- "):
            result.append(para("• " + s[2:], line)); i += 1; continue
        result.append(para(s)); i += 1
    return result

def page_number(canvas, doc):
    canvas.saveState(); canvas.setFont("LocalArial", 8); canvas.setFillColor(colors.HexColor("#667085"))
    canvas.drawString(17*mm, 12*mm, "Zippto Night Owl | Local analysis | INR")
    canvas.drawRightString(A4[0]-17*mm, 12*mm, f"{doc.page + 1}")
    canvas.restoreState()

def main():
    output = OUT / "submission_report.pdf"
    memo = OUT / "CFO_memo.pdf"
    if len(PdfReader(str(memo)).pages) != 1:
        raise ValueError("Verified CFO memo must be exactly one page")
    buffer = io.BytesIO()
    doc = BaseDocTemplate(buffer, pagesize=A4, leftMargin=16*mm, rightMargin=16*mm, topMargin=17*mm, bottomMargin=20*mm, title="Zippto Night Owl analysis report")
    doc.addPageTemplates(PageTemplate(id="body", frames=[Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)], onPage=page_number))
    story = []
    sections = [
        ("M1_data_quality.md", "M1 - Data quality and reconciliation"),
        ("M2_unit_economics.md", "M2 - Unit economics by city and hour band"),
        ("M3_answers.md", "M3 - Twelve questions and supporting SQL"),
        ("M4_experiment.md", "M4 - Free-delivery experiment"),
        ("M7_ai_judgment.md", "M7 - AI judgment and limitations"),
    ]
    for i, (filename, title) in enumerate(sections):
        if i: story.append(PageBreak())
        story.extend(make_section(filename, title))
        if filename == "M4_experiment.md":
            story.append(PageBreak())
            story.append(Paragraph("M5 - Interactive dashboard", head))
            story.append(para("The local interactive dashboard provides delivered orders, net GMV, GMV AOV, contribution margin, repeat rate and on-time percentage. Filters intersect across city, date range, week, IST hour band, day part and experiment group; the store-night table provides drill-down."))
            story.append(para("Repeat rate counts customers with two or more matching delivered orders divided by customers with at least one. It supports the entire post-launch period or an individual complete post-launch week. Partial/custom dates are marked unavailable rather than approximated. Select the night day part or hour band to see night repeat."))
            story.append(para("Group-specific margin excludes shared store-night fixed costs because the data do not identify a causal allocation between experiment arms. All-group night contribution margin includes each enabled store-night, even when it has no orders. The dashboard contains detailed embedded aggregates and should be reviewed for small-cell and commercial disclosure before public sharing."))
    doc.build(story)
    writer = PdfWriter()
    writer.append(str(memo))
    buffer.seek(0); writer.append(PdfReader(buffer))
    writer.add_metadata({"/Title": "Zippto Night Owl analysis and CFO memo", "/Subject": "Data quality, unit economics and experiment"})
    with output.open("wb") as f: writer.write(f)
    result = PdfReader(str(output))
    print(f"Created {output}: {len(result.pages)} pages (first page is CFO memo)")

if __name__ == "__main__":
    main()
