"""Extract text from one document in a process with bounded resources."""

import csv
import io
import os
import re
import resource
import sys
from contextlib import ExitStack, closing
from itertools import islice
from pathlib import Path
from zipfile import ZipFile


MAX_TEXT = 20_000
MAX_OCR_PAGES = 20
MAX_IMAGE_PIXELS = 50_000_000
IMAGE_FORMATS = {'.jpg': 'JPEG', '.jpeg': 'JPEG', '.png': 'PNG'}
OCR_RUNTIME = Path(__file__).resolve().parents[2] / '.odoo_ai_chatbot_ocr'
WORD = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
CONTROL_CHARACTERS = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')


class DocumentLimit(Exception):
    pass


class OcrUnavailable(Exception):
    pass


def _bounded(lines):
    output = []
    length = 0
    for line in lines:
        line = CONTROL_CHARACTERS.sub(' ', line).strip()
        if not line:
            continue
        length += len(line) + 1
        if length > MAX_TEXT:
            raise DocumentLimit
        output.append(line)
    return '\n'.join(output)


def _has_scan_image(page):
    """Look for a large image behind a sparse text layer such as a stamped page number."""
    resources = page.get('/Resources')
    objects = resources.get_object().get('/XObject') if resources else None
    if not objects:
        return False
    for reference in objects.get_object().values():
        image = reference.get_object()
        if (image.get('/Subtype') == '/Image'
                and image.get('/Width', 0) >= 600 and image.get('/Height', 0) >= 600):
            return True
    return False


def _ocr_engine(stack):
    packages = OCR_RUNTIME / 'python'
    if packages.is_dir():
        sys.path.append(str(packages))
    os.environ['OMP_THREAD_LIMIT'] = '1'
    models = os.environ.get('TESSDATA_PREFIX') or str(OCR_RUNTIME / 'tessdata')
    try:
        from tesserocr import PyTessBaseAPI

        return stack.enter_context(PyTessBaseAPI(path=models, lang='deu+eng'))
    except (ImportError, OSError, RuntimeError) as error:
        raise OcrUnavailable from error


class PdfOcr:
    def __init__(self, data, stack):
        self.engine = _ocr_engine(stack)
        try:
            import pypdfium2
        except (ImportError, OSError) as error:
            raise OcrUnavailable from error
        self.document = stack.enter_context(closing(pypdfium2.PdfDocument(data)))

    def page_text(self, index):
        with closing(self.document[index]) as page:
            scale = min(240 / 72, 3000 / max(page.get_size()))
            with closing(page.render(scale=scale, grayscale=True, limit_image_cache=True)) as bitmap:
                with bitmap.to_pil() as image:
                    self.engine.SetImage(image)
                    self.engine.SetSourceResolution(round(scale * 72))
                    return self.engine.GetUTF8Text().strip()


def _pdf(data):
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ValueError
    if len(reader.pages) > 80:
        raise DocumentLimit
    has_text = False
    missing_ocr = False
    attempted = 0
    ocr = None
    with ExitStack() as stack:
        for number, page in enumerate(reader.pages, 1):
            text = (page.extract_text() or '').strip()
            label = f'Page {number}'
            text_characters = sum(char.isalnum() for char in text)
            needs_ocr = page.get('/Contents') and (
                not text_characters or (text_characters < 24 and _has_scan_image(page))
            )
            if needs_ocr and not missing_ocr:
                attempted += 1
                if attempted > MAX_OCR_PAGES:
                    raise DocumentLimit
                try:
                    if ocr is None:
                        ocr = PdfOcr(data, stack)
                    recognized = ocr.page_text(number - 1)
                    if sum(char.isalnum() for char in recognized) > text_characters:
                        text = recognized
                        label += ', OCR'
                except OcrUnavailable:
                    missing_ocr = True
            if text:
                has_text = True
                yield f'[{label}]\n{text}'
                if needs_ocr and missing_ocr:
                    yield f'[{label}: scanned content could not be read because OCR is unavailable]'
            elif needs_ocr and missing_ocr:
                yield f'[{label}: OCR unavailable]'
            else:
                yield f'[{label}: no readable text]'
    if not has_text and missing_ocr:
        raise OcrUnavailable
    if not has_text:
        raise EOFError


def _image(data, suffix):
    from PIL import Image, ImageOps

    with ExitStack() as stack:
        try:
            source = stack.enter_context(Image.open(io.BytesIO(data), formats=[IMAGE_FORMATS[suffix]]))
        except Image.DecompressionBombError as error:
            raise DocumentLimit from error
        if source.width * source.height > MAX_IMAGE_PIXELS:
            raise DocumentLimit
        if getattr(source, 'n_frames', 1) != 1:
            raise ValueError
        # Resize before rotating or flattening to bound peak memory for large photos.
        source.thumbnail((3200, 3200), Image.Resampling.LANCZOS)
        oriented = stack.enter_context(ImageOps.exif_transpose(source))
        if 'A' in oriented.getbands() or 'transparency' in oriented.info:
            rgba = stack.enter_context(oriented.convert('RGBA'))
            background = stack.enter_context(Image.new('RGBA', rgba.size, 'white'))
            background.alpha_composite(rgba)
            oriented = background
        grayscale = stack.enter_context(oriented.convert('L'))
        engine = _ocr_engine(stack)
        engine.SetImage(grayscale)
        text = engine.GetUTF8Text().strip()
        if text:
            yield f'[Image, OCR]\n{text}'


def _validate_office(data):
    with ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > 1500 or sum(entry.file_size for entry in entries) > 48 * 1024 * 1024:
            raise DocumentLimit


def _docx(data):
    from defusedxml.ElementTree import fromstring

    with ZipFile(io.BytesIO(data)) as archive:
        document = fromstring(archive.read('word/document.xml'))
    body = document.find(f'{WORD}body')
    if body is None:
        raise ValueError

    def paragraph_text(node):
        return ''.join(t.text or '' for t in node.iter(f'{WORD}t'))

    for node in body:
        if node.tag == f'{WORD}tbl':
            for row in node.findall(f'{WORD}tr'):
                cells = (' '.join(paragraph_text(p) for p in cell.iter(f'{WORD}p'))
                         for cell in row.findall(f'{WORD}tc'))
                yield '\t'.join(cells)
        else:
            for paragraph in node.iter(f'{WORD}p'):
                yield paragraph_text(paragraph)


def _xlsx(data):
    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    try:
        if len(workbook.worksheets) > 20:
            raise DocumentLimit
        for sheet in workbook.worksheets:
            sheet.reset_dimensions()
            rows = sheet.iter_rows(values_only=True)
            started = False
            for number, row in enumerate(islice(rows, 2001), 1):
                if number == 2001 or len(row) > 250:
                    raise DocumentLimit
                cells = [str(cell) if cell is not None else '' for cell in row]
                if any(cells):
                    if not started:
                        yield f'[Sheet: {sheet.title}]'
                        started = True
                    yield '\t'.join(cells)
    finally:
        workbook.close()


def _text(data, suffix):
    text = data.decode('utf-8-sig')
    if any(ord(char) < 32 and char not in '\t\r\n' for char in text):
        raise ValueError
    if suffix != '.csv':
        yield text
        return
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=',;\t')
    except csv.Error:
        dialect = csv.excel
    for row in csv.reader(io.StringIO(text), dialect):
        yield '\t'.join(row)


def read_document(data, suffix):
    if suffix in ('.docx', '.xlsx'):
        _validate_office(data)
    readers = {'.pdf': _pdf, '.docx': _docx, '.xlsx': _xlsx}
    if suffix in IMAGE_FORMATS:
        lines = _image(data, suffix)
    elif suffix in readers:
        lines = readers[suffix](data)
    else:
        lines = _text(data, suffix)
    text = _bounded(lines)
    if not text:
        raise EOFError
    return text


if __name__ == '__main__':
    cpu_budget = 38 if sys.argv[1] == '.pdf' else 8
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_budget, cpu_budget))
    if sys.platform == 'linux':
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024,) * 2)
    try:
        sys.stdout.buffer.write(read_document(sys.stdin.buffer.read(), sys.argv[1]).encode('utf-8'))
    except DocumentLimit:
        sys.exit(2)
    except EOFError:
        sys.exit(3)
    except OcrUnavailable:
        sys.exit(4)
    except Exception:
        sys.exit(1)
