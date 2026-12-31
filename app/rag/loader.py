from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile
from langchain_core.documents import Document
from pypdf import PdfReader

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
_DOCX_XML_LIMIT = 16 * 1024 * 1024  # Uncompressed main XML, independent of upload size
_TEXT_SECTION_CHARS = 3000
_WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _split_long_block(block: str, max_chars: int) -> list[str]:
    """Split an oversized block along line or word boundaries rather than mid-word."""
    parts: list[str] = []
    remaining = block.strip()
    while len(remaining) > max_chars:
        split_at = remaining.rfind("\n", 0, max_chars + 1)
        if split_at < max_chars // 2:
            split_at = remaining.rfind(" ", 0, max_chars + 1)
        if split_at <= 0:
            split_at = max_chars
        chunk = remaining[:split_at].strip()
        if chunk:
            parts.append(chunk)
        remaining = remaining[split_at:].strip()
    if remaining:
        parts.append(remaining)
    return parts or [""]


def _split_into_sections(text: str, max_chars: int = _TEXT_SECTION_CHARS) -> list[str]:
    """Split plain text into page-sized sections on paragraph/line boundaries."""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not cleaned:
        return [""]
    if len(cleaned) <= max_chars:
        return [cleaned]

    sections: list[str] = []
    current: list[str] = []
    current_len = 0
    for para in cleaned.split("\n\n"):
        para = para.strip()
        if not para:
            continue
        added_len = len(para) + (2 if current else 0)
        if current and current_len + added_len > max_chars:
            sections.append("\n\n".join(current))
            current = []
            current_len = 0

        if len(para) > max_chars:
            sections.extend(_split_long_block(para, max_chars))
        else:
            current.append(para)
            current_len = sum(len(p) for p in current) + 2 * (len(current) - 1)

    if current:
        sections.append("\n\n".join(current))
    return sections or [""]


def _extract_docx_paragraph(p_elem: ET.Element) -> str:
    """Extract paragraph text preserving tabs and line breaks inside runs."""
    pieces: list[str] = []
    for node in p_elem.iter():
        if node.tag == f"{_WORD_NS}t" and node.text:
            pieces.append(node.text)
        elif node.tag == f"{_WORD_NS}tab":
            pieces.append("\t")
        elif node.tag in {f"{_WORD_NS}br", f"{_WORD_NS}cr"}:
            pieces.append("\n")
    return "".join(pieces).strip()


def _extract_docx_text(file_path: str) -> str:
    """Extract paragraph and table text cleanly from a .docx archive."""
    with zipfile.ZipFile(file_path, "r") as archive:
        if "word/document.xml" not in archive.namelist():
            raise ValueError("Invalid Word document: missing document body.")
        body_info = archive.getinfo("word/document.xml")
        if body_info.file_size > _DOCX_XML_LIMIT:
            raise ValueError("Word document body is too large (16 MiB maximum).")
        with archive.open(body_info) as stream:
            xml_bytes = stream.read(_DOCX_XML_LIMIT + 1)
        if len(xml_bytes) > _DOCX_XML_LIMIT:
            raise ValueError("Word document body is too large (16 MiB maximum).")

    root = ET.fromstring(xml_bytes)
    body = root.find(f"{_WORD_NS}body")
    container = body if body is not None else root

    blocks: list[str] = []
    for child in container:
        if child.tag == f"{_WORD_NS}p":
            line = _extract_docx_paragraph(child)
            if line:
                blocks.append(line)
        elif child.tag == f"{_WORD_NS}tbl":
            rows_text: list[str] = []
            for tr in child.findall(f"{_WORD_NS}tr"):
                cells: list[str] = []
                for tc in tr.findall(f"{_WORD_NS}tc"):
                    cell_lines = [
                        _extract_docx_paragraph(p)
                        for p in tc.iter(f"{_WORD_NS}p")
                    ]
                    cell_text = " ".join(part for part in cell_lines if part)
                    if cell_text:
                        cells.append(cell_text)
                if cells:
                    rows_text.append(" | ".join(cells))
            if rows_text:
                blocks.append("\n".join(rows_text))
        else:
            for p_elem in child.iter(f"{_WORD_NS}p"):
                line = _extract_docx_paragraph(p_elem)
                if line:
                    blocks.append(line)
    return "\n\n".join(blocks)


def _load_text_sections(file_path: str, text: str) -> list[Document]:
    sections = _split_into_sections(text)
    total = len(sections)
    return [
        Document(
            page_content=section,
            metadata={"source": str(file_path), "page": index, "total_pages": total},
        )
        for index, section in enumerate(sections)
    ]


def load_pdf(file_path: str):
    """Load all pages of a PDF file and return LangChain Documents."""
    # Preserve blank pages so the vector store converts physical page indexes
    # to the correct one-based citation numbers.
    with open(file_path, "rb") as stream:
        reader = PdfReader(stream)
        return [
            Document(
                page_content=page.extract_text() or "",
                metadata={"source": str(file_path), "page": index, "total_pages": len(reader.pages)},
            )
            for index, page in enumerate(reader.pages)
        ]


def load_document(file_path: str) -> list[Document]:
    """Load a supported document (.pdf, .docx, .txt, .md) into LangChain Documents."""
    ext = Path(file_path).suffix.lower()
    if ext == ".pdf":
        return load_pdf(file_path)
    if ext == ".docx":
        return _load_text_sections(file_path, _extract_docx_text(file_path))
    if ext in {".txt", ".md"}:
        with open(file_path, "r", encoding="utf-8", errors="replace") as stream:
            return _load_text_sections(file_path, stream.read())
    raise ValueError(f"Unsupported file format: {ext}")


def _clean_page_text(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r'(\w+)-\n(\w+)', r'\1\2', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = re.sub(r'[ \t]+', ' ', text)
    return text.strip()


def _truncate_cleanly(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    if limit <= 3:
        return text[:max(0, limit)]
    limit -= 3
    cut = text.rfind("\n", 0, limit + 1)
    if cut < limit // 2:
        cut = text.rfind(" ", 0, limit + 1)
    if cut <= 0:
        cut = limit
    return text[:cut].rstrip() + "..."


def extract_summary_sample(
    file_path: str,
    max_pages: int = 12,
    max_chars: int = 12000,
) -> tuple[str, int]:
    """
    Sample evenly distributed non-empty pages/sections across a document without
    overflowing context limits, giving fast and balanced summary coverage.
    """
    ext = Path(file_path).suffix.lower()
    if ext == ".pdf":
        reader = PdfReader(file_path)
        try:
            total_pages = len(reader.pages)
            if total_pages == 0:
                return "", 0
            return _sample_pages(
                total_pages=total_pages,
                get_page_text=lambda idx: reader.pages[idx].extract_text() or "",
                max_pages=max_pages,
                max_chars=max_chars,
            )
        finally:
            stream = getattr(reader, "stream", None)
            if callable(getattr(stream, "close", None)):
                stream.close()

    docs = load_document(file_path)
    total_pages = len(docs)
    if total_pages == 0:
        return "", 0
    return _sample_pages(
        total_pages=total_pages,
        get_page_text=lambda idx: docs[idx].page_content or "",
        max_pages=max_pages,
        max_chars=max_chars,
    )


def _sample_pages(
    total_pages: int,
    get_page_text,
    max_pages: int,
    max_chars: int,
) -> tuple[str, int]:
    if max_chars <= 0 or max_pages <= 0:
        return "", total_pages
    # Leave space for every label, a separator and at least one character.
    max_pages = min(max_pages, max(1, max_chars // (len(f"[Page {total_pages} of {total_pages}]\n") + 3)))
    if max_pages == 1:
        indices = [0]
    elif total_pages <= max_pages:
        indices = list(range(total_pages))
    else:
        indices = []
        for i in range(max_pages):
            idx = round(i * (total_pages - 1) / (max_pages - 1))
            if idx not in indices:
                indices.append(idx)

    sampled: list[tuple[int, str]] = []
    visited: set[int] = set()
    for idx in indices:
        visited.add(idx)
        cleaned = _clean_page_text(get_page_text(idx))
        if cleaned:
            sampled.append((idx, cleaned))

    # Backfill if some sampled pages were scanned/blank cover pages.
    if len(sampled) < len(indices) and len(visited) < total_pages:
        for offset_base in indices:
            if len(sampled) >= len(indices):
                break
            for candidate in (offset_base + 1, offset_base - 1):
                if 0 <= candidate < total_pages and candidate not in visited:
                    visited.add(candidate)
                    cleaned = _clean_page_text(get_page_text(candidate))
                    if cleaned:
                        sampled.append((candidate, cleaned))
                        break
        if len(sampled) < len(indices):
            for candidate in range(total_pages):
                if len(sampled) >= len(indices):
                    break
                if candidate not in visited:
                    visited.add(candidate)
                    cleaned = _clean_page_text(get_page_text(candidate))
                    if cleaned:
                        sampled.append((candidate, cleaned))

    if not sampled:
        return "", total_pages

    sampled.sort(key=lambda item: item[0])
    labels = [f"[Page {idx + 1} of {total_pages}]\n" for idx, _ in sampled]
    # Keep source text from being mistaken for a generated page header.
    texts = [re.sub(r"(?m)^\[Page (?=[0-9]+ of [0-9]+\])", "[Source page ", text)
             for _, text in sampled]
    return _fit_sections(labels, texts, max_chars), total_pages


def compact_summary_sample(sample: str, max_chars: int) -> str:
    """Shorten the original excerpts without reading or resampling the file."""
    if len(sample) <= max_chars:
        return sample
    parts = re.split(r"(?:^|\n\n)(\[Page \d+ of \d+\]\n)", sample)
    if parts[0] or len(parts) == 1:
        return _truncate_cleanly(sample, max_chars)
    return _fit_sections(parts[1::2], parts[2::2], max_chars)


def _fit_sections(labels: list[str], texts: list[str], max_chars: int) -> str:
    remaining = max_chars - sum(map(len, labels)) - 2 * (len(labels) - 1)
    if remaining < len(labels):
        return ""

    # Allocate short sections first so their unused space goes to longer pages.
    sections = [""] * len(labels)
    for rank, pos in enumerate(sorted(range(len(texts)), key=lambda i: len(texts[i]))):
        limit = remaining // (len(labels) - rank)
        excerpt = _truncate_cleanly(texts[pos], limit)
        remaining -= len(excerpt)
        sections[pos] = labels[pos] + excerpt
    return "\n\n".join(sections)


def _read_all_pages_cleaned(file_path: str) -> tuple[list[tuple[int, str]], int]:
    """Read every non-empty page/section as (0-based index, cleaned text)."""
    ext = Path(file_path).suffix.lower()
    if ext == ".pdf":
        reader = PdfReader(file_path)
        try:
            total_pages = len(reader.pages)
            pages = [
                (idx, _clean_page_text(reader.pages[idx].extract_text() or ""))
                for idx in range(total_pages)
            ]
        finally:
            stream = getattr(reader, "stream", None)
            if callable(getattr(stream, "close", None)):
                stream.close()
    else:
        docs = load_document(file_path)
        total_pages = len(docs)
        pages = [
            (idx, _clean_page_text(docs[idx].page_content or ""))
            for idx in range(total_pages)
        ]

    non_empty = [(idx, text) for idx, text in pages if text]
    return non_empty, total_pages


def extract_summary_batches(
    file_path: str,
    batch_chars: int = 9500,
    max_batches: int = 6,
) -> tuple[list[str], int]:
    """
    Split a document into consecutive batches so medium/long files (up to ~60k chars)
    are analyzed across 100% of pages without skipping sections. For huge books beyond
    `batch_chars * max_batches`, sample evenly into `max_batches` representative chunks.
    """
    non_empty, total_pages = _read_all_pages_cleaned(file_path)
    if not non_empty:
        return [], total_pages

    formatted_blocks = [
        (idx, f"[Page {idx + 1} of {total_pages}]\n{text}")
        for idx, text in non_empty
    ]

    batches: list[str] = []
    current: list[str] = []
    current_len = 0

    for _, block in formatted_blocks:
        if len(block) > batch_chars:
            if current:
                batches.append("\n\n".join(current))
                current = []
                current_len = 0
            batches.append(_truncate_cleanly(block, batch_chars))
            continue

        added = len(block) + (2 if current else 0)
        if current and current_len + added > batch_chars:
            batches.append("\n\n".join(current))
            current = [block]
            current_len = len(block)
        else:
            current.append(block)
            current_len += added

    if current:
        batches.append("\n\n".join(current))

    if len(batches) <= max_batches:
        return batches, total_pages

    # Very large document: downsample evenly across all pages to fit `max_batches`.
    max_total_chars = batch_chars * max_batches
    target_pages = min(len(non_empty), max_batches * 3)
    selected: list[tuple[int, str]] = []
    for i in range(target_pages):
        pos = round(i * (len(non_empty) - 1) / (target_pages - 1))
        item = non_empty[pos]
        if item not in selected:
            selected.append(item)

    per_page_limit = max(600, max_total_chars // len(selected))
    sampled_blocks = [
        f"[Page {idx + 1} of {total_pages}]\n{_truncate_cleanly(text, per_page_limit)}"
        for idx, text in selected
    ]

    even_batches: list[str] = []
    group: list[str] = []
    group_len = 0
    for block in sampled_blocks:
        added = len(block) + (2 if group else 0)
        if group and group_len + added > batch_chars and len(even_batches) < max_batches - 1:
            even_batches.append("\n\n".join(group))
            group = [block]
            group_len = len(block)
        else:
            group.append(block)
            group_len += added
    if group:
        even_batches.append("\n\n".join(group))

    return even_batches[:max_batches], total_pages


if __name__ == "__main__":
    docs = load_pdf("app/data/documents/ai_notes.pdf")
    print(f"Total Pages: {len(docs)}")
    print("-" * 50)
    print(docs[0].page_content)
    print("-" * 50)
    print(docs[0].metadata)
