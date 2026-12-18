"""Generate the print files from the stable HTTPS URL with qrcode[pil] and reportlab."""

import argparse
import os
from pathlib import Path
from urllib.parse import urlsplit

import qrcode
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A5
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

WEB = Path(__file__).resolve().parents[1]
WIDTH, HEIGHT = A5
INK, BLUE, MINT = "#112B4C", "#1F5BD8", "#10BCA4"


def draw_code(pdf, matrix):
    side = 302
    x, y = (WIDTH - side) / 2, 150
    cell = side / len(matrix)
    pdf.setFillColor(HexColor("#FFFFFF"))
    pdf.roundRect(x, y, side, side, 21, fill=1, stroke=0)
    # Fill the matrix as one vector path, preserving the quiet zone on every side.
    path = pdf.beginPath()
    for row, pixels in enumerate(reversed(matrix)):
        for col, dark in enumerate(pixels):
            if dark:
                path.rect(x + col * cell, y + row * cell, cell, cell)
    pdf.setFillColor(HexColor(INK))
    pdf.drawPath(path, fill=1, stroke=0, fillMode=1)
    pdf.setLineCap(1)
    pdf.setLineWidth(4)
    for dx, dy in [(1, 1), (1, -1), (-1, 1), (-1, -1)]:
        pdf.saveState()
        pdf.translate(x + (side if dx < 0 else 0), y + (side if dy < 0 else 0))
        pdf.scale(dx, dy)
        pdf.setStrokeColor(HexColor(BLUE if dx == dy else MINT))
        corner = pdf.beginPath()
        corner.moveTo(0, 38)
        corner.lineTo(0, 21)
        corner.curveTo(0, 9, 9, 0, 21, 0)
        corner.lineTo(38, 0)
        pdf.drawPath(corner)
        pdf.restoreState()


def poster(target, url, matrix):
    fonts = Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts"
    for name, file in [("Semi", "seguisb"), ("Bold", "segoeuib"), ("Heavy", "seguibl")]:
        pdfmetrics.registerFont(TTFont(name, str(fonts / (file + ".ttf"))))
    pdf = Canvas(str(target), pagesize=A5, pageCompression=1, invariant=1)
    pdf.setTitle("MediVoice Edge | Quét mã để trải nghiệm")
    pdf.setAuthor("MediVoice Edge")
    pdf.linearGradient(0, 80, WIDTH, HEIGHT, [HexColor("#E9F1FF"), HexColor("#EDFFF9")])

    def label(x, y, value, size, font="Bold", color=INK, centered=False):
        pdf.setFillColor(HexColor(color))
        pdf.setFont(font, size)
        draw = pdf.drawCentredString if centered else pdf.drawString
        draw(x, y, value)

    pdf.setLineCap(1)
    pdf.setLineWidth(2)
    for i, h in enumerate([4, 8, 12, 19, 10, 7, 14, 21, 14, 7, 3]):
        pdf.setStrokeColor(HexColor(MINT if i < 6 else BLUE))
        pdf.line(31 + i * 3, 554 - h / 2, 31 + i * 3, 554 + h / 2)
    label(70, 548, "MediVoice", 17)
    label(70 + pdfmetrics.stringWidth("MediVoice ", "Bold", 17), 548, "Edge", 17, color=BLUE)
    label(29, 504, "Quét mã để thử", 30, "Heavy")
    label(31, 478, "Scan to try MediVoice", 16, "Semi", BLUE)
    mascot = WEB / "public/assets/medibot.png"
    pdf.drawImage(str(mascot), WIDTH - 151, 451, 144, 144, mask="auto")
    draw_code(pdf, matrix)
    domain = urlsplit(url).hostname
    size = min(14, 356 / pdfmetrics.stringWidth(domain, "Bold", 1))
    label(WIDTH / 2, 123, domain, size, color=BLUE, centered=True)
    pdf.linkURL(url, (24, 116, WIDTH - 24, 453), relative=0, thickness=0)
    pdf.setFillColor(HexColor("#FFFFFF"))
    pdf.rect(0, 0, WIDTH, 104, fill=1, stroke=0)
    pdf.setStrokeColor(HexColor("#C3D6EF"))
    pdf.setLineWidth(0.8)
    pdf.line(WIDTH / 2, 40, WIDTH / 2, 82)
    for x, title, subtitle in [
        (WIDTH / 4, "Xem demo 2 phút", "Watch the 2-minute demo"),
        (WIDTH * 3 / 4, "Thử dịch Việt - Anh", "Try Vietnamese - English"),
    ]:
        label(x, 67, title, 14.5, centered=True)
        label(x, 48, subtitle, 11, "Semi", "#46617D", True)
    label(WIDTH / 2, 20, "Không cần cài ứng dụng   •   No app required", 10.5, "Semi", "#00766C", True)
    pdf.showPage()
    pdf.save()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Production root, e.g. https://example.org")
    parser.add_argument("--out", type=Path, default=WEB / "qr")
    args = parser.parse_args()
    root = urlsplit(args.url)
    if (root.scheme != "https" or not root.hostname or root.hostname != root.netloc
            or root.path not in ("", "/") or root.query or root.fragment):
        parser.error("Provide a stable HTTPS origin without query parameters or paths.")
    home = f"https://{root.hostname}/"
    args.out.mkdir(parents=True, exist_ok=True)
    for filename, url in [
        ("MediVoice-QR.png", home),
        ("MediVoice-QR-App.png", home + "app/?lang=vi"),
        ("MediVoice-QR-VSL-ASL.png", home + "app/?lang=vi#/ki-hieu"),
    ]:
        qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_Q, box_size=48, border=5)
        qr.add_data(url)
        qr.make(fit=True)
        qr.make_image(fill_color=INK, back_color="white").save(args.out / filename, dpi=(600, 600))
        if url == home:
            poster(args.out / "MediVoice-QR-A5.pdf", home, qr.get_matrix())


if __name__ == "__main__":
    main()
