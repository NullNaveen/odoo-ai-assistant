import base64
import binascii
import os
import subprocess
import sys
import time
import unicodedata
from pathlib import Path, PureWindowsPath

from odoo import _
from odoo.exceptions import UserError

from .document_reader import IMAGE_FORMATS


MAX_FILES = 3
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_UPLOAD_BYTES = 12 * 1024 * 1024
MAX_UPLOAD_TEXT = 24_000
FORMATS = {'.pdf', '.docx', '.xlsx', '.csv', '.txt', '.md'} | IMAGE_FORMATS.keys()
READER = Path(__file__).with_name('document_reader.py')


def extract_documents(uploads):
    if uploads is None:
        return []
    if not isinstance(uploads, list) or len(uploads) > MAX_FILES:
        raise UserError(_("Attach up to three files per message."))
    inputs = []
    total_bytes = 0
    for upload in uploads:
        if not isinstance(upload, dict) or not isinstance(upload.get('name'), str):
            raise UserError(_("Invalid attachment. Please select the file again."))
        name = PureWindowsPath(upload['name']).name
        name = ''.join(char for char in name if not unicodedata.category(char).startswith('C')).strip()
        suffix = Path(name).suffix.lower()
        if suffix not in FORMATS:
            raise UserError(_("Supported formats are PDF, DOCX, XLSX, CSV, TXT, MD, JPG, JPEG and PNG."))
        encoded = upload.get('data')
        if not isinstance(encoded, str) or not encoded:
            raise UserError(_("Invalid attachment. Please select the file again."))
        if len(encoded) > 4 * ((MAX_FILE_BYTES + 2) // 3):
            raise UserError(_("Each file must be at most 8 MB, with 12 MB total per message."))
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            raise UserError(_("Invalid attachment. Please select the file again.")) from None
        total_bytes += len(data)
        if len(data) > MAX_FILE_BYTES or total_bytes > MAX_UPLOAD_BYTES:
            raise UserError(_("Each file must be at most 8 MB, with 12 MB total per message."))
        inputs.append((name[:180], suffix, data))

    documents = []
    total_text = 0
    deadline = time.monotonic() + 45
    reader_env = {key: os.environ[key] for key in ('PYTHONPATH', 'TESSDATA_PREFIX', 'LANG') if key in os.environ}
    for name, suffix, data in inputs:
        timeout = min(42 if suffix == '.pdf' else 12, deadline - time.monotonic())
        if timeout <= 0:
            raise UserError(_("Reading %s took too long. Try a smaller document.", name))
        try:
            result = subprocess.run(
                [sys.executable, str(READER), suffix], input=data, capture_output=True,
                timeout=timeout, env=reader_env,
            )
        except subprocess.TimeoutExpired:
            raise UserError(_("Reading %s took too long. Try a smaller document.", name)) from None
        if result.returncode == 3:
            raise UserError(_("%s contains no readable text. Try a clearer scan.", name))
        if result.returncode == 4:
            raise UserError(_("OCR is unavailable for %s. Contact your administrator or upload a document with readable text.", name))
        if result.returncode == 2:
            if suffix in IMAGE_FORMATS:
                raise UserError(_("%s is too large to read. Try a smaller image or crop it to the document.", name))
            raise UserError(_("%s has too much content. Upload an excerpt.", name))
        if result.returncode:
            if suffix in IMAGE_FORMATS:
                raise UserError(_("Could not read %s. Upload a valid still image in JPG, JPEG or PNG format.", name))
            raise UserError(_("Could not read %s. Check its format and remove any password protection.", name))
        text = result.stdout.decode('utf-8')
        total_text += len(text)
        if total_text > MAX_UPLOAD_TEXT:
            raise UserError(_("The attachments contain too much text together. Upload a shorter selection."))
        documents.append({'name': name, 'text': text})
    return documents
