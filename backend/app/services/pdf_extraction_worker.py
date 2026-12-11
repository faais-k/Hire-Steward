"""Bounded subprocess for candidate PDF page extraction. Reads bytes and writes JSON."""

from io import BytesIO
import json
import math
import os
import sys


MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 40
MAX_CHARS = 250_000
MAX_BLOCKS = 2_000
MAX_MEMORY = 384 * 1024 * 1024


class ExtractionRejected(Exception):
    pass


def limit_memory() -> None:
    if os.name != "nt":
        import resource

        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        cap = min(MAX_MEMORY, hard) if hard != resource.RLIM_INFINITY else MAX_MEMORY
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
        return

    import ctypes as c
    import ctypes.wintypes as w

    class BasicLimits(c.Structure):
        _fields_ = [
            ("process_time", c.c_longlong), ("job_time", c.c_longlong), ("flags", w.DWORD),
            ("min_ws", c.c_size_t), ("max_ws", c.c_size_t), ("active", w.DWORD),
            ("affinity", c.c_size_t), ("priority", w.DWORD), ("scheduling", w.DWORD),
        ]

    class ExtendedLimits(c.Structure):
        _fields_ = [
            ("basic", BasicLimits), ("io_counts", c.c_ulonglong * 6), ("process_memory", c.c_size_t),
            ("job_memory", c.c_size_t), ("peak_process", c.c_size_t), ("peak_job", c.c_size_t),
        ]

    api = c.WinDLL("kernel32", use_last_error=True)
    api.CreateJobObjectW.argtypes, api.CreateJobObjectW.restype = [c.c_void_p, w.LPCWSTR], w.HANDLE
    api.SetInformationJobObject.argtypes = [w.HANDLE, w.INT, c.c_void_p, w.DWORD]
    api.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    api.GetCurrentProcess.restype = w.HANDLE
    api.CloseHandle.argtypes = [w.HANDLE]
    limits = ExtendedLimits()
    limits.basic.flags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
    limits.process_memory = MAX_MEMORY
    job = api.CreateJobObjectW(None, None)
    if not job:
        raise ExtractionRejected("PDF_RESOURCE_FENCE_UNAVAILABLE")
    try:
        if not (api.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits))
                and api.AssignProcessToJobObject(job, api.GetCurrentProcess())):
            raise ExtractionRejected("PDF_RESOURCE_FENCE_UNAVAILABLE")
    finally:
        api.CloseHandle(job)


def extract(body: bytes) -> dict:
    from pdfminer.converter import PDFPageAggregator
    from pdfminer.layout import LAParams, LTContainer, LTTextBox
    from pdfminer.pdfdocument import PDFDocument, PDFEncryptionError
    from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
    from pdfminer.pdfpage import PDFPage
    from pdfminer.pdfparser import PDFParser

    if len(body) > MAX_BYTES:
        raise ExtractionRejected("FILE_TOO_LARGE")
    if not body.startswith(b"%PDF-"):
        raise ExtractionRejected("INVALID_PDF_HEADER")
    try:
        document = PDFDocument(PDFParser(BytesIO(body)), caching=False)
    except PDFEncryptionError:
        raise ExtractionRejected("ENCRYPTED_PDF_UNSUPPORTED") from None
    if document.encryption is not None:
        raise ExtractionRejected("ENCRYPTED_PDF_UNSUPPORTED")

    class VisibleTextLayout(PDFPageAggregator):
        def render_string(self, textstate, sequence, ncs, graphicstate):
            if textstate.render not in {3, 7}:
                return super().render_string(textstate, sequence, ncs, graphicstate)
            # Advance the PDF text position without retaining explicitly invisible glyphs.
            parent = self.cur_item
            self.cur_item = LTContainer(parent.bbox)
            try:
                return super().render_string(textstate, sequence, ncs, graphicstate)
            finally:
                self.cur_item = parent

    resources = PDFResourceManager(caching=False)
    layout = VisibleTextLayout(resources, laparams=LAParams(line_margin=0.8, boxes_flow=0.5))
    interpreter = PDFPageInterpreter(resources, layout)
    blocks = []
    count = page = 0
    for page, source in enumerate(PDFPage.create_pages(document), 1):
        if page > MAX_PAGES:
            raise ExtractionRejected("PDF_PAGE_LIMIT")
        interpreter.process_page(source)
        for region in layout.get_result():
            if not isinstance(region, LTTextBox):
                continue
            text = "\n".join(line.rstrip() for line in region.get_text().splitlines()).strip()
            if not text:
                continue
            count += len(text)
            if count > MAX_CHARS or len(blocks) >= MAX_BLOCKS:
                raise ExtractionRejected("PDF_TEXT_LIMIT")
            if not all(math.isfinite(point) for point in region.bbox):
                raise ExtractionRejected("INVALID_PDF")
            blocks.append({"page": page, "bbox": [round(point, 3) for point in region.bbox], "text": text})
    if not page:
        raise ExtractionRejected("INVALID_PDF")
    if not blocks:
        raise ExtractionRejected("OCR_REQUIRED")
    return {"page_count": page, "blocks": blocks}


if __name__ == "__main__":
    import logging

    logging.disable(logging.CRITICAL)
    try:
        limit_memory()
        result = extract(sys.stdin.buffer.read(MAX_BYTES + 1))
    except ExtractionRejected as reason:
        result = {"error": str(reason)}
    except MemoryError:
        result = {"error": "PDF_MEMORY_LIMIT"}
    except Exception:
        result = {"error": "INVALID_PDF"}
    sys.stdout.write(json.dumps(result))
