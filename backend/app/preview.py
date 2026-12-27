"""Draws a PDF's first page as a JPEG:  python -m app.preview file.pdf > page.jpg

It runs on its own, so a PDF made to crash or hang the drawing can't take the app with it.
"""
import sys

import pypdfium2

WIDTH, HEIGHT = 1000, 1400


def draw(path: str, out) -> None:
    with pypdfium2.PdfDocument(path) as pdf:
        pdf.init_forms()  # so that filled-in fields are drawn too
        page = pdf[0]
        width, height = page.get_size()
        image = page.render(scale=min(WIDTH / width, HEIGHT / height)).to_pil()
        image.convert("RGB").save(out, "JPEG", quality=82)


if __name__ == "__main__":
    draw(sys.argv[1], sys.stdout.buffer)
