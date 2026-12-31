#!/usr/bin/env python3
"""
Yukikoe Document Engine 0.2 — adattato per Yukikoe 0.7.4
Modulo Python indipendente, offline e thread-safe per l'estrazione strutturata
di contenuti da documenti: PDF (testo selezionabile), DOCX, XLSX, CSV, TXT,
Markdown e JSON.

Licenze dipendenze runtime:
- pypdf: BSD-3-Clause
- python-docx: MIT (transitiva: lxml BSD-3-Clause, typing_extensions PSF-2.0)
- openpyxl: MIT (transitiva: et_xmlfile MIT)
- stdlib Python: PSF-2.0

Non esegue macro, formule, codice o connessioni di rete.
Non implementa OCR, RAG, embedding o persistenza su database.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import csv
import datetime
import io
import math
import json
import os
from pathlib import Path
import re
import threading
from typing import Any, Iterable, Literal
import zipfile

SupportedFormat = Literal["pdf", "docx", "xlsx", "csv", "txt", "md", "json"]

_EXT_TO_FORMAT: dict[str, SupportedFormat] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".xlsx": "xlsx",
    ".csv": "csv",
    ".txt": "txt",
    ".text": "txt",
    ".md": "md",
    ".markdown": "md",
    ".json": "json",
}

_ZIP_BOMB_MAX_RATIO = 100.0
_ZIP_BOMB_MAX_FILES = 2000
_ZIP_BOMB_MAX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024  # 200 MB


@dataclass(slots=True)
class ExtractOptions:
    """Opzioni e limiti di sicurezza per l'estrazione documentale."""

    max_file_bytes: int = 25 * 1024 * 1024          # 25 MB
    max_pages: int = 50                             # Limite pagine PDF
    max_sections: int = 500                         # Limite complessivo sezioni
    max_rows_per_sheet: int = 1000                  # Limite righe per foglio XLSX / CSV
    max_total_rows: int = 5000                      # Limite complessivo righe XLSX
    max_cells_per_sheet: int = 10000                # Limite celle per foglio XLSX
    max_total_cells: int = 25000                    # Limite complessivo celle XLSX
    max_output_chars: int = 200_000                 # Limite caratteri complessivo (text + sections)
    selected_pages: list[int] | None = None         # Numerazione 1-based per PDF
    selected_sheets: list[str] | None = None        # Nomi fogli per XLSX
    csv_delimiter: str | None = None                # Auto-rilevato se None
    encoding_candidates: tuple[str, ...] = (
        "utf-8-sig",
        "utf-8",
        "cp932",
        "shift_jis",
        "euc-jp",
        "cp1252",
        "latin-1",
    )
    max_zip_uncompressed_bytes: int = _ZIP_BOMB_MAX_UNCOMPRESSED_BYTES
    max_zip_files: int = _ZIP_BOMB_MAX_FILES
    max_zip_ratio: float = _ZIP_BOMB_MAX_RATIO

    def validate(self) -> None:
        """Valida tutti i limiti configurabili."""
        positive_int_fields = (
            ("max_file_bytes", self.max_file_bytes),
            ("max_pages", self.max_pages),
            ("max_sections", self.max_sections),
            ("max_rows_per_sheet", self.max_rows_per_sheet),
            ("max_total_rows", self.max_total_rows),
            ("max_cells_per_sheet", self.max_cells_per_sheet),
            ("max_total_cells", self.max_total_cells),
            ("max_output_chars", self.max_output_chars),
            ("max_zip_uncompressed_bytes", self.max_zip_uncompressed_bytes),
            ("max_zip_files", self.max_zip_files),
        )
        for name, value in positive_int_fields:
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"Opzione non valida '{name}': deve essere un intero > 0 (ricevuto {value!r}).")
        if not isinstance(self.max_zip_ratio, (int, float)) or isinstance(self.max_zip_ratio, bool) or not math.isfinite(self.max_zip_ratio) or self.max_zip_ratio <= 0:
            raise ValueError(f"Opzione non valida 'max_zip_ratio': deve essere > 0 (ricevuto {self.max_zip_ratio!r}).")
        if self.selected_pages is not None and not all(isinstance(p, int) and not isinstance(p, bool) for p in self.selected_pages):
            raise ValueError("selected_pages deve contenere solo numeri interi.")
        if self.selected_sheets is not None and not all(isinstance(s, str) for s in self.selected_sheets):
            raise ValueError("selected_sheets deve contenere solo stringhe.")
        if self.csv_delimiter is not None and (not isinstance(self.csv_delimiter, str) or len(self.csv_delimiter) != 1):
            raise ValueError("csv_delimiter deve essere un singolo carattere oppure None.")


@dataclass(slots=True)
class DocumentSection:
    """Sezione strutturata del documento."""

    kind: str
    label: str
    text: str
    reference: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class DocumentResult:
    """Risultato strutturato e serializzabile in JSON."""

    filename: str
    detected_format: str
    size_bytes: int
    text: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    sections: list[DocumentSection] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    needs_ocr: bool = False
    ocr_candidate_pages: list[int] = field(default_factory=list)
    truncated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "detected_format": self.detected_format,
            "size_bytes": self.size_bytes,
            "text": self.text,
            "metadata": self.metadata,
            "sections": [s.to_dict() for s in self.sections],
            "warnings": list(self.warnings),
            "errors": list(self.errors),
            "needs_ocr": self.needs_ocr,
            "ocr_candidate_pages": list(self.ocr_candidate_pages),
            "truncated": self.truncated,
        }

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)


class _Budget:
    """Gestore condiviso del budget di caratteri e sezioni durante l'estrazione."""

    def __init__(self, opts: ExtractOptions, result: DocumentResult) -> None:
        self.opts = opts
        self.result = result
        self.chars_used = 0
        self.sections_used = 0
        self._warned_chars = False
        self._warned_sections = False

    @property
    def exhausted(self) -> bool:
        return self.chars_used >= self.opts.max_output_chars or self.sections_used >= self.opts.max_sections

    def add_section(
        self,
        kind: str,
        label: str,
        text: str,
        reference: dict[str, Any] | None = None,
        *,
        allow_empty: bool = False,
    ) -> bool:
        """
        Aggiunge una sezione rispettando i limiti globali max_sections e max_output_chars.
        Restituisce True se è possibile continuare, False se il budget è esaurito.
        """
        if self.sections_used >= self.opts.max_sections:
            self.result.truncated = True
            if not self._warned_sections:
                self.result.warnings.append(f"Numero sezioni limitato a {self.opts.max_sections}.")
                self._warned_sections = True
            return False

        remaining = self.opts.max_output_chars - self.chars_used
        if remaining <= 0 and (text or not allow_empty):
            self.result.truncated = True
            if not self._warned_chars:
                self.result.warnings.append(f"Testo estratto troncato al limite globale di {self.opts.max_output_chars} caratteri.")
                self._warned_chars = True
            return False

        sec_text = text
        if len(sec_text) > remaining:
            sec_text = sec_text[:remaining]
            self.result.truncated = True
            if not self._warned_chars:
                self.result.warnings.append(f"Testo estratto troncato al limite globale di {self.opts.max_output_chars} caratteri.")
                self._warned_chars = True

        self.result.sections.append(
            DocumentSection(
                kind=kind,
                label=label,
                text=sec_text,
                reference=reference or {},
            )
        )
        self.chars_used += len(sec_text)
        self.sections_used += 1
        return self.chars_used < self.opts.max_output_chars and self.sections_used < self.opts.max_sections

    def finalize_text(self, separator: str = "\n\n") -> None:
        combined = separator.join(s.text for s in self.result.sections if s.text != "")
        if len(combined) > self.opts.max_output_chars:
            combined = combined[: self.opts.max_output_chars]
            self.result.truncated = True
            if not self._warned_chars:
                self.result.warnings.append(f"Testo estratto troncato al limite globale di {self.opts.max_output_chars} caratteri.")
                self._warned_chars = True
        self.result.text = combined


def _check_zip_safety(data: bytes, opts: ExtractOptions, label: str) -> None:
    """Controllo anti ZIP-bomb per DOCX e XLSX."""
    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            infos = zf.infolist()
            if len(infos) > opts.max_zip_files:
                raise ValueError(
                    f"Archivio {label} rifiutato: troppi file interni ({len(infos)} > {opts.max_zip_files})."
                )
            total_uncompressed = 0
            total_compressed = 0
            for info in infos:
                name = info.filename.lower()
                if info.flag_bits & 1 or name.endswith("vbaproject.bin") or "/activex/" in name:
                    raise ValueError(f"Archivio {label} con contenuto attivo o cifrato non supportato.")
                total_uncompressed += info.file_size
                total_compressed += max(info.compress_size, 0)
                if total_uncompressed > opts.max_zip_uncompressed_bytes:
                    raise ValueError(
                        f"Archivio {label} rifiutato: dimensione decompressa eccessiva "
                        f"({total_uncompressed} > {opts.max_zip_uncompressed_bytes} byte)."
                    )
            if total_compressed > 0:
                ratio = total_uncompressed / total_compressed
                if ratio > opts.max_zip_ratio:
                    raise ValueError(
                        f"Archivio {label} rifiutato: rapporto di compressione sospetto ({ratio:.1f}x)."
                    )
    except zipfile.BadZipFile as exc:
        raise ValueError(f"Archivio {label} corrotto o non valido: {exc}") from exc


def _looks_binary_bytes(data: bytes) -> bool:
    """
    Rileva payload binari arbitrari senza penalizzare testi giapponesi
    (UTF-8, UTF-16 con BOM, Shift-JIS/CP932, EUC-JP).
    """
    if not data:
        return False
    # UTF-16 / UTF-32 con BOM sono testo valido
    if data.startswith((b"\xff\xfe", b"\xfe\xff", b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return False
    sample = data[:4096]
    if b"\x00" in sample:
        return True
    # Conta byte di controllo ASCII non stampabili (esclusi \t, \n, \r, \f)
    ctrl = sum(1 for b in sample if b < 0x20 and b not in (9, 10, 12, 13))
    return (ctrl / len(sample)) > 0.05


def _decode_bytes(data: bytes, opts: ExtractOptions) -> tuple[str, str]:
    """Decodifica byte con supporto UTF-16 BOM e catena encoding sicura."""
    if not data:
        return "", "utf-8"

    if data.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return data.decode("utf-32"), "utf-32"
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16"), "utf-16"

    for enc in opts.encoding_candidates:
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace"), "utf-8-replace"


def _detect_format(filename: str, data: bytes) -> str:
    """Rileva il formato reale combinando magic bytes e estensione."""
    ext = Path(filename).suffix.lower()

    if data.startswith(b"%PDF-"):
        return "pdf"

    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
                names = set(zf.namelist())
                if any(n.startswith("word/") for n in names):
                    return "docx"
                if any(n.startswith("xl/") for n in names):
                    return "xlsx"
        except zipfile.BadZipFile:
            pass
        if ext in (".docx", ".xlsx"):
            return _EXT_TO_FORMAT[ext]
        return "unknown_zip"

    if ext in _EXT_TO_FORMAT:
        return _EXT_TO_FORMAT[ext]

    stripped = data.lstrip()
    if stripped.startswith((b"{", b"[")):
        return "json"

    return "unknown"


def _serialize_cell_value(val: Any) -> Any:
    """Conserva il tipo originale serializzabile JSON di una cella Excel."""
    if val is None or isinstance(val, (bool, int, float, str)):
        return val
    if isinstance(val, (datetime.datetime, datetime.date, datetime.time)):
        return val.isoformat()
    return str(val)


def _extract_pdf(data: bytes, opts: ExtractOptions, result: DocumentResult, budget: _Budget) -> None:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        result.errors.append(
            f"Dipendenza mancante 'pypdf'. Installa con: pip install pypdf ({exc})"
        )
        return

    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
    except Exception as exc:
        result.errors.append(f"Impossibile leggere il PDF: {exc}")
        return

    if reader.is_encrypted:
        result.errors.append("PDF protetto da password/crittografia: estrazione non eseguita.")
        result.metadata["encrypted"] = True
        return

    total_pages = len(reader.pages)
    result.metadata["total_pages"] = total_pages
    if reader.metadata:
        for k in ("/Title", "/Author", "/Subject", "/Creator", "/Producer"):
            val = reader.metadata.get(k)
            if val:
                result.metadata[k.lstrip("/").lower()] = str(val)

    if total_pages == 0:
        result.warnings.append("PDF vuoto (0 pagine).")
        return

    if opts.selected_pages is not None:
        page_indices = [
            p - 1 for p in opts.selected_pages
            if isinstance(p, int) and 1 <= p <= total_pages
        ]
        ignored = [p for p in opts.selected_pages if not (isinstance(p, int) and 1 <= p <= total_pages)]
        if ignored:
            result.warnings.append(f"Pagine richieste fuori intervallo ignorate: {ignored}")
    else:
        page_indices = list(range(total_pages))

    if len(page_indices) > opts.max_pages:
        page_indices = page_indices[: opts.max_pages]
        result.truncated = True
        result.warnings.append(f"Numero pagine limitato a {opts.max_pages} su {total_pages}.")

    ocr_candidates: list[int] = []

    for idx in page_indices:
        if budget.exhausted:
            result.truncated = True
            break

        page_num = idx + 1
        page = reader.pages[idx]
        extract_failed = False
        try:
            page_text = page.extract_text() or ""
        except Exception as exc:
            result.warnings.append(f"Errore estrazione pagina {page_num}: {exc}")
            page_text = ""
            extract_failed = True

        has_images = False
        try:
            has_images = len(getattr(page, "images", [])) > 0
        except Exception:
            has_images = False

        if extract_failed:
            page_status = "extraction_failed"
            ocr_candidates.append(page_num)
        elif page_text.strip():
            page_status = "text"
        elif has_images:
            page_status = "image_only"
            ocr_candidates.append(page_num)
        else:
            page_status = "empty_or_unreadable"
            # No text and no detected image: blank or vector-only page, not confirmed scan.
            result.warnings.append(f"Pagina {page_num} senza testo o immagini rilevate (vuota o vettoriale).")

        budget.add_section(
            kind="page",
            label=f"page_{page_num}",
            text=page_text,
            reference={
                "page": page_num,
                "total_pages": total_pages,
                "status": page_status,
                "has_images": has_images,
            },
            allow_empty=True,
        )

    budget.finalize_text()
    if ocr_candidates:
        result.needs_ocr = True
        result.ocr_candidate_pages = ocr_candidates
        result.warnings.append(
            f"Pagine prive di testo selezionabile (candidate OCR): {ocr_candidates}."
        )


def _iter_docx_block_items(parent: Any) -> Iterable[tuple[str, Any]]:
    from docx.document import Document as _Document
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    parent_elm = parent.element.body if isinstance(parent, _Document) else parent._tc
    for child in parent_elm.iterchildren():
        if isinstance(child, CT_P):
            yield "paragraph", Paragraph(child, parent)
        elif isinstance(child, CT_Tbl):
            yield "table", Table(child, parent)


def _extract_docx(data: bytes, opts: ExtractOptions, result: DocumentResult, budget: _Budget) -> None:
    _check_zip_safety(data, opts, "DOCX")
    try:
        from docx import Document
    except ImportError as exc:
        result.errors.append(
            f"Dipendenza mancante 'python-docx'. Installa con: pip install python-docx ({exc})"
        )
        return

    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        result.errors.append(f"Impossibile leggere il DOCX: {exc}")
        return

    props = doc.core_properties
    for attr in ("title", "author", "subject", "category"):
        val = getattr(props, attr, None)
        if val:
            result.metadata[attr] = str(val)

    para_count = 0
    table_count = 0

    for kind, item in _iter_docx_block_items(doc):
        if budget.exhausted:
            result.truncated = True
            break

        if kind == "paragraph":
            text = (item.text or "").strip()
            if not text:
                continue
            para_count += 1
            style_name = getattr(getattr(item, "style", None), "name", "") or ""
            is_heading = style_name.lower().startswith("heading") or style_name.lower() == "title"
            sec_kind = "heading" if is_heading else "paragraph"
            budget.add_section(
                kind=sec_kind,
                label=f"{sec_kind}_{para_count}",
                text=text,
                reference={"order": para_count + table_count, "style": style_name},
            )
        elif kind == "table":
            table_count += 1
            rows_txt = [
                " | ".join(c.text.replace("\n", " ").strip() for c in row.cells)
                for row in item.rows
            ]
            table_text = "\n".join(rows_txt)
            budget.add_section(
                kind="table",
                label=f"table_{table_count}",
                text=table_text,
                reference={
                    "order": para_count + table_count,
                    "table_index": table_count,
                    "rows": len(item.rows),
                },
            )

    result.metadata["paragraphs"] = para_count
    result.metadata["tables"] = table_count
    budget.finalize_text()
    if not result.text.strip():
        result.warnings.append("Documento DOCX privo di testo estraibile.")


def _extract_xlsx(data: bytes, opts: ExtractOptions, result: DocumentResult, budget: _Budget) -> None:
    _check_zip_safety(data, opts, "XLSX")
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        result.errors.append(
            f"Dipendenza mancante 'openpyxl'. Installa con: pip install openpyxl ({exc})"
        )
        return

    wb_formulas = None
    wb_values = None
    try:
        wb_formulas = load_workbook(io.BytesIO(data), data_only=False, read_only=True, keep_links=False)
        wb_values = load_workbook(io.BytesIO(data), data_only=True, read_only=True, keep_links=False)

        all_sheets = list(wb_formulas.sheetnames)
        result.metadata["sheet_names"] = all_sheets

        if opts.selected_sheets is not None:
            sheet_names = [s for s in opts.selected_sheets if s in all_sheets]
            missing = [s for s in opts.selected_sheets if s not in all_sheets]
            if missing:
                result.warnings.append(f"Fogli richiesti non trovati: {missing}")
        else:
            sheet_names = all_sheets

        total_rows_used = 0
        total_cells_used = 0

        for sname in sheet_names:
            if budget.exhausted:
                result.truncated = True
                break
            ws_f = wb_formulas[sname]
            ws_v = wb_values[sname]
            cells_data: list[dict[str, Any]] = []
            lines: list[str] = [f"[Foglio: {sname}]"]
            row_count = 0
            cell_count = 0
            sheet_truncated = False
            remaining_chars = max(0, opts.max_output_chars - budget.chars_used - len(lines[0]))
            for row_f, row_v in zip(ws_f.iter_rows(), ws_v.iter_rows()):
                if row_count >= opts.max_rows_per_sheet or total_rows_used >= opts.max_total_rows:
                    sheet_truncated = True
                    result.truncated = True
                    result.warnings.append(f"Foglio '{sname}' troncato per limite righe.")
                    break
                row_count += 1
                total_rows_used += 1

                row_items: list[str] = []
                for cell_f, cell_v in zip(row_f, row_v):
                    val_f = cell_f.value
                    val_v = cell_v.value
                    if val_f is None and val_v is None:
                        continue
                    if cell_count >= opts.max_cells_per_sheet or total_cells_used >= opts.max_total_cells:
                        sheet_truncated = True
                        result.truncated = True
                        result.warnings.append(f"Foglio '{sname}' troncato per limite celle.")
                        break
                    cell_count += 1
                    total_cells_used += 1

                    coord = cell_f.coordinate
                    # Verifica tipo effettivo della cella per le formule (data_type == 'f')
                    is_formula = getattr(cell_f, "data_type", None) == "f"
                    cached_available = val_v is not None
                    serialized_val = _serialize_cell_value(val_v)

                    entry: dict[str, Any] = {
                        "cell": coord,
                        "data_type": getattr(cell_f, "data_type", None),
                        "is_formula": is_formula,
                        "cached_value": serialized_val,
                        "cached_value_available": cached_available,
                    }
                    if is_formula:
                        entry["formula"] = _serialize_cell_value(val_f)
                        val_str = str(serialized_val) if cached_available else "N/A"
                        row_items.append(f"{coord}={val_str} (formula: {val_f})")
                    else:
                        row_items.append(f"{coord}={serialized_val}")
                    cost = len(row_items[-1]) + 3
                    if cost > remaining_chars:
                        row_items.pop()
                        sheet_truncated = result.truncated = True
                        result.warnings.append("Foglio troncato per limite caratteri.")
                        break
                    remaining_chars -= cost
                    cells_data.append(entry)

                if row_items:
                    lines.append(" | ".join(row_items))
                if sheet_truncated:
                    break

            sheet_text = "\n".join(lines)
            budget.add_section(
                kind="sheet",
                label=sname,
                text=sheet_text,
                reference={
                    "sheet": sname,
                    "rows_processed": row_count,
                    "cells_extracted": len(cells_data),
                    "cells": cells_data,
                },
            )

        budget.finalize_text()
    except Exception as exc:
        result.errors.append(f"Impossibile leggere l'XLSX: {exc}")
    finally:
        if wb_formulas is not None:
            wb_formulas.close()
        if wb_values is not None:
            wb_values.close()


def _extract_csv(data: bytes, opts: ExtractOptions, result: DocumentResult, budget: _Budget) -> None:
    if _looks_binary_bytes(data):
        result.errors.append("Il file CSV sembra contenere byte binari non validi.")
        return

    text, enc = _decode_bytes(data, opts)
    result.metadata["encoding"] = enc
    if not text.strip():
        result.warnings.append("File CSV vuoto.")
        return

    delimiter = opts.csv_delimiter
    if not delimiter:
        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            delimiter = dialect.delimiter
        except csv.Error:
            delimiter = ","
    result.metadata["delimiter"] = delimiter

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows: list[list[str]] = []
    lines: list[str] = []
    headers: list[str] = []
    row_count = 0
    for row in reader:
        if row_count >= opts.max_rows_per_sheet:
            result.truncated = True
            result.warnings.append(f"CSV troncato a {opts.max_rows_per_sheet} righe.")
            break
        row_count += 1
        if row_count == 1:
            headers = list(row)
        rows.append(list(row))
        lines.append(" | ".join(row))

    joined = "\n".join(lines)
    result.metadata["rows"] = len(rows)
    result.metadata["columns"] = len(headers)
    result.metadata["headers"] = headers

    budget.add_section(
        kind="csv",
        label="csv_table",
        text=joined,
        reference={
            "rows": len(rows),
            "columns": len(headers),
            "headers": headers,
            "delimiter": delimiter,
        },
    )
    budget.finalize_text()


def _extract_text_or_md(
    data: bytes,
    fmt: str,
    opts: ExtractOptions,
    result: DocumentResult,
    budget: _Budget,
) -> None:
    if _looks_binary_bytes(data):
        result.errors.append(f"Il file {fmt.upper()} contiene byte binari e non è testo valido.")
        return

    text, enc = _decode_bytes(data, opts)
    result.metadata["encoding"] = enc
    if not text.strip():
        result.warnings.append(f"Documento {fmt.upper()} vuoto.")
        return

    if fmt == "md":
        heading_re = re.compile(r"^(#{1,6})\s+(.*)$")
        current_label = "intro"
        current_lines: list[str] = []
        sec_idx = 0

        for line in text.splitlines():
            m = heading_re.match(line)
            if m:
                if current_lines:
                    sec_idx += 1
                    if not budget.add_section(
                        kind="markdown",
                        label=current_label,
                        text="\n".join(current_lines).strip(),
                        reference={"section_index": sec_idx},
                    ):
                        result.truncated = True
                        current_lines = []
                        break
                    current_lines = []
                current_label = m.group(2).strip()
            current_lines.append(line)

        if current_lines and not budget.exhausted:
            sec_idx += 1
            budget.add_section(
                kind="markdown",
                label=current_label,
                text="\n".join(current_lines).strip(),
                reference={"section_index": sec_idx},
            )
    else:
        budget.add_section(
            kind="text",
            label="body",
            text=text,
            reference={"chars": len(text)},
        )

    budget.finalize_text(separator="\n\n")


def _extract_json(data: bytes, opts: ExtractOptions, result: DocumentResult, budget: _Budget) -> None:
    if _looks_binary_bytes(data):
        result.errors.append("Il file JSON contiene byte binari non validi.")
        return

    text, enc = _decode_bytes(data, opts)
    result.metadata["encoding"] = enc
    if not text.strip():
        result.warnings.append("File JSON vuoto.")
        return

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        result.errors.append(f"JSON non valido: {exc}")
        return

    pretty = json.dumps(parsed, ensure_ascii=False, indent=2)
    result.metadata["json_type"] = type(parsed).__name__
    if isinstance(parsed, dict):
        result.metadata["top_level_keys"] = list(parsed.keys())[:50]
    elif isinstance(parsed, list):
        result.metadata["item_count"] = len(parsed)

    budget.add_section(
        kind="json",
        label="root",
        text=pretty,
        reference={"type": type(parsed).__name__},
    )
    budget.finalize_text()


class DocumentExtractor:
    """Interfaccia pubblica thread-safe per l'estrazione di documenti."""

    def __init__(self, default_options: ExtractOptions | None = None) -> None:
        self.default_options = default_options or ExtractOptions()
        self.default_options.validate()
        self._lock = threading.RLock()

    def extract_file(
        self,
        path: str | os.PathLike[str],
        options: ExtractOptions | None = None,
    ) -> DocumentResult:
        opts = options or self.default_options
        try:
            opts.validate()
        except ValueError as exc:
            return DocumentResult(
                filename=Path(path).name,
                detected_format="unknown",
                size_bytes=0,
                errors=[str(exc)],
            )

        p = Path(path)
        if not p.exists() or not p.is_file():
            return DocumentResult(
                filename=p.name,
                detected_format="unknown",
                size_bytes=0,
                errors=[f"File non trovato o non valido: {p}"],
            )

        # Lettura effettivamente limitata a max_file_bytes + 1 anche se il file cresce durante la lettura
        with p.open("rb") as f:
            data = f.read(opts.max_file_bytes + 1)

        if len(data) > opts.max_file_bytes:
            return DocumentResult(
                filename=p.name,
                detected_format=_EXT_TO_FORMAT.get(p.suffix.lower(), "unknown"),
                size_bytes=len(data),
                errors=[
                    f"File troppo grande (> limite {opts.max_file_bytes} byte)."
                ],
            )
        return self.extract_bytes(data, filename=p.name, options=opts)

    def extract_bytes(
        self,
        data: bytes,
        *,
        filename: str = "document",
        options: ExtractOptions | None = None,
    ) -> DocumentResult:
        opts = options or self.default_options
        try:
            opts.validate()
        except ValueError as exc:
            return DocumentResult(
                filename=filename,
                detected_format="unknown",
                size_bytes=0,
                errors=[str(exc)],
            )

        if not isinstance(data, (bytes, bytearray)):
            return DocumentResult(
                filename=filename,
                detected_format="unknown",
                size_bytes=0,
                errors=[f"Input non valido: attesi bytes, ricevuto {type(data).__name__}."],
            )
        raw = bytes(data)
        size = len(raw)
        if size > opts.max_file_bytes:
            return DocumentResult(
                filename=filename,
                detected_format=_EXT_TO_FORMAT.get(Path(filename).suffix.lower(), "unknown"),
                size_bytes=size,
                errors=[
                    f"File troppo grande ({size} byte > limite {opts.max_file_bytes} byte)."
                ],
            )

        detected = _detect_format(filename, raw)
        result = DocumentResult(
            filename=filename,
            detected_format=detected,
            size_bytes=size,
        )

        ext_fmt = _EXT_TO_FORMAT.get(Path(filename).suffix.lower())
        if ext_fmt and detected != "unknown" and detected != ext_fmt:
            result.warnings.append(
                f"Estensione '{Path(filename).suffix}' non coerente con il contenuto rilevato ('{detected}')."
            )

        if size == 0:
            result.warnings.append("Documento vuoto (0 byte).")
            return result

        budget = _Budget(opts, result)
        try:
            with self._lock:
                if detected == "pdf":
                    _extract_pdf(raw, opts, result, budget)
                elif detected == "docx":
                    _extract_docx(raw, opts, result, budget)
                elif detected == "xlsx":
                    _extract_xlsx(raw, opts, result, budget)
                elif detected == "csv":
                    _extract_csv(raw, opts, result, budget)
                elif detected in ("txt", "md"):
                    _extract_text_or_md(raw, detected, opts, result, budget)
                elif detected == "json":
                    _extract_json(raw, opts, result, budget)
                else:
                    result.errors.append(f"Formato non supportato: {detected}")
        except ValueError as exc:
            result.errors.append(str(exc))
        except Exception as exc:
            result.errors.append(f"Errore imprevisto durante l'estrazione: {exc}")

        # Text and references have separate bounds: no unlimited duplicate cell/header data.
        limit = opts.max_output_chars
        used = 0
        for sec in result.sections:
            sec.label = sec.label[:min(256, limit)]
            ref = sec.reference
            if len(json.dumps(ref, ensure_ascii=False, default=str)) + used > limit:
                sec.reference = {k:v for k,v in ref.items() if k in
                                 ("page", "total_pages", "status", "has_images", "section_index",
                                  "order", "table_index", "rows", "columns", "rows_processed",
                                  "cells_extracted", "chars", "type")}
                result.truncated = True
            used += len(json.dumps(sec.reference, ensure_ascii=False, default=str))
        if len(json.dumps(result.metadata, ensure_ascii=False, default=str)) > limit:
            result.metadata = {k:v for k,v in result.metadata.items()
                               if isinstance(v,(int,bool)) or isinstance(v,str) and len(v)<=64}
            result.truncated = True
        if result.truncated and not any("limit" in w.lower() or "troncat" in w.lower() for w in result.warnings):
            result.warnings.append("Contenuto strutturato limitato.")
        return result


def _worker():
    """Private subprocess protocol; no document bytes written to a file."""
    import resource
    import sys
    try:
        # CPU cap plus wall clock enforced by caller. RLIMIT_AS is effective on Linux;
        # Darwin may not enforce it, so do not claim a hard RAM cap on macOS.
        resource.setrlimit(resource.RLIMIT_CPU, (25, 26))
        if sys.platform.startswith("linux"):
            resource.setrlimit(resource.RLIMIT_AS, (768*1024**2, 768*1024**2))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        name=json.loads(sys.stdin.buffer.readline(2048))
        data=sys.stdin.buffer.read(10*1024**2+1)
        opts=ExtractOptions(max_file_bytes=10*1024**2,max_pages=30,max_sections=300,
                            max_output_chars=16000,max_zip_uncompressed_bytes=64*1024**2)
        r=DocumentExtractor(opts).extract_bytes(data,filename=name)
        if r.errors:
            message = ("Il PDF è cifrato o protetto. Carica una copia non protetta del documento."
                       if r.metadata.get("encrypted") else "Documento non leggibile, non supportato o dipendenza mancante.")
            print(json.dumps({"error":message}))
            return
        chunks=[]; remaining=16000; clipped=r.truncated
        for sec in r.sections:
            label=sec.label[:100]
            if sec.kind=="page": label="Pagina "+str(sec.reference.get("page"))
            elif sec.kind=="sheet": label="Foglio "+label
            part=f"[{label}]\n{sec.text}\n"
            if len(part)>remaining:
                clipped=True
            chunks.append(part[:remaining])
            remaining-=len(chunks[-1])
            if remaining<=0:break
        print(json.dumps({"format":r.detected_format,"text":"".join(chunks) if r.text.strip() else "",
                          "truncated":clipped,"ocr_pages":r.ocr_candidate_pages,
                          "warnings":bool(r.warnings)},ensure_ascii=True))
    except Exception:
        print(json.dumps({"error":"Estrazione documentale non riuscita."}))


if __name__=="__main__":
    _worker()
