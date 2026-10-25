"""Fake PDF statements for the PDF parser's tests, drawn with reportlab (a dev dependency) so
no real statement is ever committed. Each page is a list of lines, each line a list of
(x, text) pairs; lines are drawn 14 points apart from the top of the page."""

import io

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


def pdf_bytes(*pages, font_size=9, line_gap=14, password=None, no_spaces=False):
    """`no_spaces` draws each word on its own with a space's width between, and no space
    characters, the way BMO's statements are made."""
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter, encrypt=password)
    width, height = letter
    for lines in pages:
        pdf.setFont("Helvetica", font_size)
        y = height - 50
        for line in lines:
            if line is not None:
                for x, text in line:
                    if x < 0:
                        # A negative x right-aligns the text at -x, like a statement's amounts.
                        x = -x - pdf.stringWidth(text, "Helvetica", font_size)
                    if no_spaces:
                        space = pdf.stringWidth(" ", "Helvetica", font_size)
                        for word in text.split(" "):
                            pdf.drawString(x, y, word)
                            x += pdf.stringWidth(word, "Helvetica", font_size) + space
                    else:
                        pdf.drawString(x, y, text)
            y -= line_gap
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


# Column positions shared by the fake statements: date, description, then right edges of the
# amount columns.
DATE, DESCRIPTION, OUT, IN, BALANCE = 40, 110, -380, -460, -560


def bank_statement(rows, preamble=None, header=None):
    """A chequing statement page: an address block and account number, then a
    Date / Description / Withdrawals / Deposits / Balance table."""
    preamble = preamble or [
        [(40, "Bank of Montreal")],
        [(40, "Jane Example"), (400, "Account number 1234 5678-901")],
        [(40, "123 Example Street, Toronto ON M5V 2T6")],
        [(40, "For the period ending October 31, 2026")],
        None,
    ]
    header = header or [
        (DATE, "Date"),
        (DESCRIPTION, "Description"),
        (OUT, "Withdrawals ($)"),
        (IN, "Deposits ($)"),
        (BALANCE, "Balance ($)"),
    ]
    return [*preamble, header, *rows]
