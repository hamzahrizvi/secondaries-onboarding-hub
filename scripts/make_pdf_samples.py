"""Build the two PDF samples (WO-9) with reportlab (dev only). Every name is invented.

    python scripts/make_pdf_samples.py
"""
import csv
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
NOTE = "Invented sample for testing. Harrowgate Partners and every name here are made up."

# Two investors in one fund. Tallisford's ending balance has two digits swapped: the deliberate R1 break.
HARROWGATE = [
    {"Investor": "Ashwell County Pension Scheme", "Total Commitment": "20,000,000.00", "Cumulative Contributions": "15,000,000.00",
     "Cumulative Distributions": "3,000,000.00", "Recallable Distributions": "0.00", "Unfunded Commitment": "5,000,000.00",
     "Beginning Capital Balance": "14,312,500.00", "Contributions (Period)": "1,000,000.00",
     "Distributions (Period)": "375,000.00", "Net Gain/(Loss)": "(312,500.00)", "Ending Capital Balance": "USD 14,625,000.00"},
    {"Investor": "Tallisford Family Office", "Total Commitment": "5,000,000.00", "Cumulative Contributions": "3,750,000.00",
     "Cumulative Distributions": "750,000.00", "Recallable Distributions": "250,000.00", "Unfunded Commitment": "1,500,000.00",
     "Beginning Capital Balance": "3,578,125.00", "Contributions (Period)": "250,000.00",
     "Distributions (Period)": "93,750.00", "Net Gain/(Loss)": "21,875.00", "Ending Capital Balance": "USD 3,765,250.00"},
]


def harrowgate(path: Path) -> None:
    c = canvas.Canvas(str(path), pagesize=A4, invariant=1)  # invariant: same bytes on every build
    c.setTitle("Harrowgate Partners capital account statements, Q2 2026")
    for inv in HARROWGATE:
        y = 780
        c.setFont("Helvetica-Bold", 15)
        c.drawString(60, y, "Harrowgate Partners LLP")
        c.setFont("Helvetica", 11)
        c.drawString(60, y - 20, "Capital Account Statement")
        y -= 60
        for label, value in [("Fund:", "Harrowgate Secondaries Fund V"), ("Investor:", inv["Investor"]),
                             ("As of", "30 June 2026"), ("Currency:", "USD")]:
            c.drawString(60, y, label)
            c.drawString(200, y, value)
            y -= 18
        y -= 14
        for label, value in inv.items():
            if label == "Investor":
                continue
            c.drawString(60, y, label + " " + "." * 40)
            c.drawRightString(530, y, value)
            y -= 18
        c.setFont("Helvetica-Oblique", 8)
        c.drawString(60, 60, NOTE)
        c.showPage()
    c.save()


def larchwick_q4(path: Path) -> None:
    rows = list(csv.reader(open(SAMPLES / "larchwick_fund_services_2026Q4.csv", encoding="utf-8")))
    head, body = rows[0], rows[1:]
    cell = ParagraphStyle("c", fontName="Helvetica", fontSize=6, leading=7.5)
    bold = ParagraphStyle("b", parent=cell, fontName="Helvetica-Bold")

    def table(part):
        t = Table([[Paragraph(h, bold) for h in head]] + [[Paragraph(v, cell) for v in r] for r in part],
                  colWidths=[72, 72, 46, 26] + [52] * 11)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return t

    title = ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=12, leading=16)
    doc = SimpleDocTemplate(str(path), pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=30, bottomMargin=30,
                            title="Larchwick Fund Services capital accounts, Q4 2026", invariant=1)
    small = ParagraphStyle("n", fontName="Helvetica-Oblique", fontSize=7)
    doc.build([Paragraph("Larchwick Fund Services: capital accounts at 31 December 2026", title), Spacer(0, 8),
               table(body[:5]), PageBreak(), table(body[5:]), Spacer(0, 8),
               Paragraph("Invented sample for testing. Every fund, investor and administrator here is made up.", small)])


if __name__ == "__main__":
    harrowgate(SAMPLES / "harrowgate_partners_2026Q2_statement.pdf")
    larchwick_q4(SAMPLES / "larchwick_fund_services_2026Q4.pdf")
    print("wrote the two PDF samples in", SAMPLES)
