# ADR-0038 — PDF extractor licensing

**Status** Accepted for dependency deferral. The project license and PyMuPDF distribution decision remain open.  
**Date** 2026-12-04

## Decision

Keep PyMuPDF and MuPDF out of the build. Artifex offers them under AGPLv3 or a commercial agreement. This public checkout has no top-level project license, and the project records contain no approved Artifex grant. Before adding PyMuPDF, the repository owner must document the project license and approve an AGPLv3 compliance plan for the intended distribution and any network use, or approve an Artifex agreement that covers how the project will ship and run. Review any applicable notices, Corresponding Source obligations, and network source offers against the exact use. [Artifex licensing](https://artifex.com/licensing) · [PyMuPDF license terms](https://github.com/pymupdf/PyMuPDF/blob/main/COPYING)

## Permissive alternatives

Evaluate **pdfminer.six** first for born-digital PDFs with citations that point to a page region. It is MIT-licensed and exposes a page hierarchy of text boxes, lines, and characters with geometry. Its upstream runtime requirements, `charset-normalizer` and `cryptography`, are already locked in Hire-steward. Reading order uses heuristics, so multicolumn text and anchor accuracy need corpus verification. Link annotations and OCR require separate evaluation. [License](https://github.com/pdfminer/pdfminer.six/blob/master/LICENSE) · [Page extraction](https://pdfminersix.readthedocs.io/en/latest/tutorial/extract_pages.html) · [Character geometry](https://pdfminersix.readthedocs.io/en/latest/howto/character_properties.html) · [Layout algorithm](https://pdfminersix.readthedocs.io/en/latest/topic/converting_pdf_to_text.html) · [Package requirements](https://github.com/pdfminer/pdfminer.six/blob/master/pyproject.toml) · [Workspace lock](../../uv.lock)

- **pypdf** is a BSD-3-Clause alternative for page text and link annotations. Upstream documents incorrect visitor coordinates on some complex pages, so use it as a comparator for text extraction and annotation reads. [License](https://github.com/py-pdf/pypdf/blob/main/LICENSE) · [Text extraction](https://pypdf.readthedocs.io/en/stable/user/extract-text.html) · [Annotations](https://pypdf.readthedocs.io/en/stable/user/reading-pdf-annotations.html)
- **pypdfium2** is a permissive option for rendered-page checks and character boxes. It bundles native PDFium in common wheels. Evaluate exact binary notices and platform support, and account for PDFium's threading restrictions. [Licensing](https://pypdfium2.readthedocs.io/en/stable/readme.html#licensing) · [Character rectangles](https://pypdfium2.readthedocs.io/en/stable/python_api.html#pypdfium2.PdfTextPage.get_charbox) · [Threading restrictions](https://pypdfium2.readthedocs.io/en/stable/python_api.html#incompatibility-with-threading)

## Adoption criteria

The checked lockfile and workspace environment contain ReportLab for fixture generation and none of the proposed extractors. The comparison is based on upstream documentation. Before adopting a dependency, pin and review the candidate release, then verify it with synthetic compressed, multicolumn, rotated, Unicode, blank, scanned, encrypted, and unused-form PDFs. Verify that visible text is retained, unrendered document content cannot become a citation, and text and link annotations keep distinct anchors. Check page geometry and exact UTF-8 citation slices, with limits on decoded input, output, time, and memory.

Use a new extractor version for new evidence. Preserve the original PDF and stored normalized text, and keep historical previews pinned to their recorded extractor and text hash. [Evidence provenance](ADR-0011-candidate-evidence-storage-and-provenance.md)
