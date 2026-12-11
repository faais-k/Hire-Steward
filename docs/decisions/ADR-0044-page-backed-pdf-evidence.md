# ADR-0044 — Page-backed PDF evidence

New PDF intake uses version `hire-steward-doc-parser-v3` and MIT-licensed `pdfminer.six` `20260107`. The owner has supplied no project distribution license or Artifex grant for PyMuPDF. Retain ADR-0038's exclusion of PyMuPDF and MuPDF. [Upstream package and license](https://pypi.org/project/pdfminer.six/20260107/) · [Earlier license decision](ADR-0038-pdf-extractor-licensing.md).

Parse page content in a single bounded child process. Limits are 10 MiB input, 40 pages, 2,000 text blocks, 250,000 characters, 384 MiB process memory and ten seconds. Windows uses a Job Object and POSIX uses an address-space limit. A missing resource fence fails extraction. Save original and normalized bytes independently with the extractor version. Expose page number, bounding box in PDF points and UTF-8 range for each location. Preserve the historical V1 and V2 replay paths and verify the regenerated normalized hash before returning saved coordinates.

The pinned build is newer than the two CMap security fixes listed by the maintainers. The child environment excludes user CMap overrides and application secrets. [Maintainer security advisories](https://github.com/pdfminer/pdfminer.six/security/advisories).

The parser handles born-digital page text and conservative layout ordering. Scanned and blank documents require OCR. Encrypted and malformed files are rejected. Complex tables remain text blocks, and visual effects such as overlapping drawings may require manual inspection. The application never automatically verifies extracted claims. PDF generation uses the existing separate renderer.
