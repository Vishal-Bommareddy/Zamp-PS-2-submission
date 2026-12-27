"""Refuse bad uploads before anything else sees them."""
import io
import secrets
import subprocess
import sys
import warnings
from functools import lru_cache
from pathlib import Path
from threading import Lock

from PIL import Image
from pypdf import PdfReader

MAX_PAGES = 20
Image.MAX_IMAGE_PIXELS = 50_000_000
ONE_PHOTO = Lock()  # opening a huge photo takes about 200 MB, so they wait their turn
ONE_PAGE = Lock()


class FileError(Exception):
    """The message is safe to show."""


def check_file(filename: str, content: bytes, max_mb: int) -> str:
    """Returns the real file ending, judged by the content and not the name."""
    if not content:
        raise FileError(f"{filename} is empty")
    if len(content) > max_mb * 1024 * 1024:
        raise FileError(f"{filename} is larger than {max_mb} MB")
    if content.startswith(b"%PDF-"):
        return _check_pdf(filename, content)
    if content.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")):
        try:
            with ONE_PHOTO, warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(content), formats=("JPEG", "PNG")) as image:
                    image.load()
                    return ".jpg" if image.format == "JPEG" else ".png"
        except Exception:
            raise FileError(f"{filename} is damaged or too large. Please send it again") from None
    raise FileError(f"{filename} isn't a PDF, JPG or PNG")


def _check_pdf(filename: str, content: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(content))
        locked = reader.is_encrypted
        pages = 0 if locked else len(reader.pages)
    except Exception:
        raise FileError(f"{filename} is damaged. Please send it again") from None
    if locked:
        raise FileError(f"{filename} is password-protected. Please send an unlocked copy")
    if not pages:
        raise FileError(f"{filename} has no pages")
    if pages > MAX_PAGES:
        raise FileError(f"{filename} has more than {MAX_PAGES} pages")
    return ".pdf"


def store_file(folder: Path, content: bytes, ending: str) -> Path:
    """The vendor's file name is never used as a path."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{secrets.token_hex(16)}{ending}"
    path.write_bytes(content)
    return path


@lru_cache(maxsize=64)
def _draw(path: str) -> bytes:
    with ONE_PAGE:
        return subprocess.run([sys.executable, "-m", "app.preview", path], cwd=Path(__file__).resolve().parent.parent,
                              capture_output=True, timeout=15, check=True).stdout


def first_page(path: str) -> bytes | None:
    """A picture of a PDF's first page, or None if it can't be drawn. The stored file never changes."""
    try:
        return _draw(path)
    except (subprocess.SubprocessError, OSError):
        return None
