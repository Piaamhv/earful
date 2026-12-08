"""Turn the material you give Earful (files, web pages, pasted text) into plain text."""
from __future__ import annotations

import io
from pathlib import Path

import requests
from bs4 import BeautifulSoup

MAX_SOURCE_CHARS = 120_000  # about 30k tokens: plenty for an episode, kind to small local models


def text_from_file(name: str, data: bytes) -> str:
    suffix = Path(name).suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    if suffix in (".html", ".htm"):
        return _html_to_text(data.decode("utf-8", errors="replace"))
    return data.decode("utf-8", errors="replace")  # .txt, .md, .csv, code, ...


MAX_DOWNLOAD = 25 * 1024 * 1024  # a web page or PDF bigger than this isn't read


def text_from_url(url: str) -> str:
    from urllib.parse import urlparse

    if urlparse(url).scheme not in ("http", "https"):
        raise ValueError("only web links (http:// or https://) can be read")
    with requests.get(url, timeout=30, stream=True, headers={"User-Agent": "Mozilla/5.0 (Macintosh) Earful/0.14"}) as r:
        r.raise_for_status()
        data = bytearray()
        for chunk in r.iter_content(65536):
            data += chunk
            if len(data) > MAX_DOWNLOAD:
                raise ValueError("the page is larger than 25 MB")
        if "pdf" in r.headers.get("content-type", ""):
            return text_from_file("page.pdf", bytes(data))
        return _html_to_text(bytes(data).decode(r.encoding or "utf-8", errors="replace"))


def _html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "aside", "form", "noscript", "svg"]):
        tag.decompose()
    main = soup.find("article") or soup.find("main") or soup.body or soup
    lines = [line.strip() for line in main.get_text("\n").splitlines()]
    return "\n".join(line for line in lines if line)


def combine(sources: list[tuple[str, str]]) -> str:
    """Join (label, text) pairs, trimmed so the whole fits in MAX_SOURCE_CHARS."""
    sources = [(label, text.strip()) for label, text in sources if text and text.strip()]
    if not sources:
        return ""
    share = MAX_SOURCE_CHARS // len(sources)
    parts = []
    for label, text in sources:
        if len(text) > share:
            text = text[:share] + "\n[...trimmed...]"
        parts.append(f"=== SOURCE: {label} ===\n{text}")
    return "\n\n".join(parts)
