import re
from langchain_core.documents import Document
from pypdf import PdfReader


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


def _clean_page_text(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r'(\w+)-\n(\w+)', r'\1\2', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = re.sub(r'[ \t]+', ' ', text)
    return text.strip()


def extract_summary_sample(
    file_path: str,
    max_pages: int = 10,
    max_chars: int = 7500,
) -> tuple[str, int]:
    """
    Quickly sample evenly distributed pages across an entire PDF without parsing
    every page, giving fast and balanced full-document coverage for summaries.
    """
    reader = PdfReader(file_path)
    total_pages = len(reader.pages)
    if total_pages == 0:
        return "", 0

    if total_pages <= max_pages:
        indices = list(range(total_pages))
    else:
        indices = []
        for i in range(max_pages):
            idx = round(i * (total_pages - 1) / (max_pages - 1))
            if idx not in indices:
                indices.append(idx)

    per_page_limit = max(600, max_chars // len(indices))
    sections: list[str] = []
    total_len = 0

    for idx in indices:
        raw_text = reader.pages[idx].extract_text() or ""
        cleaned = _clean_page_text(raw_text)
        if not cleaned:
            continue

        excerpt = cleaned[:per_page_limit]
        block = f"[Page {idx + 1} of {total_pages}]\n{excerpt}"
        if total_len + len(block) > max_chars:
            remaining = max_chars - total_len
            if remaining > 200:
                sections.append(block[:remaining])
            break

        sections.append(block)
        total_len += len(block)

    return "\n\n".join(sections), total_pages


if __name__ == "__main__":
    docs = load_pdf("app/data/documents/ai_notes.pdf")
    print(f"Total Pages: {len(docs)}")
    print("-" * 50)
    print(docs[0].page_content)
    print("-" * 50)
    print(docs[0].metadata)
