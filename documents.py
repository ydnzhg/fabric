"""Opens what a patient sends on the Plan or Messages page: a PDF, a photo, or a text file."""
import io

import pillow_heif
from PIL import Image, ImageOps, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import PyPdfError

pillow_heif.register_heif_opener()          # iPhone photos

MAX_FILE = 10 * 1024 * 1024
MAX_PAGES, MAX_TEXT = 10, 20_000            # a visit note is short, and longer files cost more to read
Image.MAX_IMAGE_PIXELS = 60_000_000


class DocumentError(Exception):
    """The message is shown to the patient."""


def read(data: bytes, ai) -> tuple[str, bytes | None]:
    """The words in the file, and the PDF itself if it was one. A photo is copied out by the AI first,
    so every task can still be checked against the words in the note."""
    if len(data) > MAX_FILE:
        raise DocumentError("That file is larger than 10 MB.")
    if data.startswith(b"%PDF"):
        try:
            pages = PdfReader(io.BytesIO(data)).pages
            if len(pages) > MAX_PAGES:
                raise DocumentError(f"That PDF has more than {MAX_PAGES} pages. Please add only the instructions.")
            return check("\n".join(page.extract_text() for page in pages)), data
        except (PyPdfError, ValueError, KeyError):
            raise DocumentError("I could not open that PDF. Try typing the instructions instead.")
    try:
        photo = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        try:
            return check(data.decode("utf-8")), None
        except UnicodeDecodeError:
            raise DocumentError("I could not open that file. Please send a photo, a PDF, or a text file.")
    photo.thumbnail((1568, 1568))
    out = io.BytesIO()
    photo.save(out, "JPEG", quality=88)
    text = check(ai.read_photo(out.getvalue(), data))
    if not text.strip():
        raise DocumentError("I could not read any words in that photo. Please try again in better light, or type the instructions.")
    return text, None


def check(text: str) -> str:
    if len(text) > MAX_TEXT:
        raise DocumentError("That is very long. Please add only the instructions.")
    return text
