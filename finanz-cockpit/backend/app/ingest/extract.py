"""Turn an uploaded file into text (and page images for vision models). Fully offline."""
import io
from pathlib import Path

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".heic"}
TEXT_SUFFIXES = {".txt", ".csv", ".md", ".xml", ".json"}
SUPPORTED = IMAGE_SUFFIXES | TEXT_SUFFIXES | {".pdf", ".docx", ".xlsx"}


def _decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _ocr(image) -> str:
    import pytesseract
    from PIL import ImageOps

    image = ImageOps.exif_transpose(image).convert("L")
    if image.width < 1600:           # screenshots are small; upscaling helps Tesseract
        factor = 1600 / image.width
        image = image.resize((1600, int(image.height * factor)))
    return pytesseract.image_to_string(image, lang="deu+eng+fra+ita", config="--psm 6")


def _png(image) -> bytes:
    buffer = io.BytesIO()
    image = image.convert("RGB")
    image.thumbnail((1800, 1800))
    image.save(buffer, "PNG")
    return buffer.getvalue()


def extract(path: Path) -> tuple[str, str, list[bytes]]:
    """Return (text, method, page_images)."""
    suffix = path.suffix.lower()
    if suffix in TEXT_SUFFIXES:
        return _decode(path.read_bytes()), "text", []
    if suffix == ".docx":
        import docx

        document = docx.Document(str(path))
        parts = [p.text for p in document.paragraphs]
        for table in document.tables:
            parts += ["  ".join(cell.text for cell in row.cells) for row in table.rows]
        return "\n".join(parts), "word", []
    if suffix == ".xlsx":
        import openpyxl

        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        lines = []
        for sheet in book.worksheets:
            for row in sheet.iter_rows(values_only=True):
                if any(v is not None for v in row):
                    lines.append(";".join("" if v is None else str(getattr(v, "date", lambda: v)()) for v in row))
        return "\n".join(lines), "excel", []
    if suffix == ".pdf":
        return _extract_pdf(path)
    if suffix in IMAGE_SUFFIXES:
        from PIL import Image

        image = Image.open(path)
        return _ocr(image), "ocr", [_png(image)]
    raise ValueError(f"Unsupported file type: {suffix}")


def _extract_pdf(path: Path) -> tuple[str, str, list[bytes]]:
    import pdfplumber
    import pypdfium2

    with pdfplumber.open(path) as pdf:
        pages = [page.extract_text(layout=False) or "" for page in pdf.pages[:60]]
    text = "\n".join(pages)
    if len(text.strip()) >= 40 * max(1, len(pages)):
        return text, "pdf", []
    # Scanned PDF: render and OCR.
    document = pypdfium2.PdfDocument(path)
    ocr_pages, images = [], []
    for index in range(min(len(document), 20)):
        image = document[index].render(scale=2.5).to_pil()
        ocr_pages.append(_ocr(image))
        if index < 4:
            images.append(_png(image))
    document.close()
    return "\n".join(ocr_pages), "ocr", images
