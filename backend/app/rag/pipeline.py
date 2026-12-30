"""Prepare cited passages from the original 10-K used during acquisition."""

import re
from collections.abc import Iterator
from hashlib import sha256

from bs4 import BeautifulSoup
from pydantic import BaseModel, computed_field

from app.models.schemas import Evidence
from app.tools.sec_edgar import FilingDocument, FilingReference

_TITLES = {
    "1": r"business",
    "1A": r"risk factors",
    "7": r"management['’]?s discussion (?:and|&) analysis(?: of financial condition and results of operations)?",
}
_ITEM = re.compile(r"item\s*(\d{1,2}[a-c]?)(?:\s*([.:–—-])\s*|\s+|$)(.*)", re.I)
_HIDDEN = re.compile(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", re.I)
_PAGE = re.compile(
    r"table of contents|part [iv]+|page \d+(?: of \d+)?|.{0,80}\|\s*(?:\d{4} )?form 10-k\s*\|\s*\d+",
    re.I,
)
_BLOCK = {"p", "div", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6"}
_SKIP = {
    "head",
    "script",
    "style",
    "noscript",
    "ix:header",
    "ix:hidden",
    "ix:resources",
    "footer",
    "nav",
}


class DocumentChunk(BaseModel):
    filing: FilingReference
    section: str
    index: int
    start_word: int
    text: str

    @computed_field
    @property
    def chunk_id(self) -> str:
        key = (
            self.filing.cik,
            self.filing.accession_number,
            self.section,
            self.start_word,
            self.text,
        )
        return sha256(repr(key).encode()).hexdigest()

    @computed_field
    @property
    def evidence(self) -> Evidence:
        end = self.start_word + len(self.text.split())
        return Evidence(
            source="SEC EDGAR",
            url=self.filing.url,
            accession_number=self.filing.accession_number,
            filed_on=self.filing.filed_on,
            locator=f"{self.filing.form} · {self.section} · words {self.start_word + 1}–{end}",
        )


def _blocks(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in reversed(soup.find_all(True)):
        if (
            tag.name in _SKIP
            or tag.has_attr("hidden")
            or tag.get("aria-hidden") == "true"
            or _HIDDEN.search(tag.get("style", ""))
        ):
            tag.decompose()
        elif (
            tag.name == "a"
            and tag.get("href", "").startswith("#")
            and tag.parent.get_text(strip=True) == tag.get_text(strip=True)
            and _ITEM.fullmatch(tag.get_text(strip=True))
        ):
            tag.decompose()
        elif tag.name in {"td", "th"}:
            tag.insert_after(" ")
        elif tag.name in _BLOCK:
            # Keep inline spans together, including words split by formatting.
            if tag.name in {"p", "div"} and tag.find_parent(["td", "th"]):
                tag.insert_after("\x1e" if tag.find_next_sibling(["div", "p"]) else " ")
            elif (
                tag.name in {"p", "div"}
                and tag.string
                and re.fullmatch(r"\d{1,3}", tag.string.strip())
            ):
                tag.decompose()
            else:
                tag.insert_before("\x1e")
                tag.insert_after("\x1e")
    lines = [" ".join(line.split()) for line in soup.get_text().split("\x1e")]
    return [line for line in lines if line and not _PAGE.fullmatch(line)]


def extract_sections(html: str) -> dict[str, str]:
    """Collect bounded item bodies. A missing item has no entry."""
    lines = _blocks(html)
    sections = {}
    current = None
    body = []
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if line.lower() == "item" and i < len(lines):
            line += " " + lines[i]
            i += 1
        match = _ITEM.fullmatch(line)
        number, separator, title = match.groups() if match else ("", None, "")
        number = number.upper()
        pattern = _TITLES.get(number)
        # Require a full title for supported items, including split headings.
        # Other items can close the section without becoming extraction targets.
        heading = bool(number) and (not title or separator or title[0].isupper())
        if pattern:
            heading = not title
            for extra in range(min(2, len(lines) - i), -1, -1):
                candidate = " ".join([title, *lines[i : i + extra]]).strip().rstrip(".:")
                if re.fullmatch(pattern, candidate, re.I):
                    title = candidate
                    heading = True
                    i += extra
                    break
        if not heading:
            if current and (not body or body[-1] != line):
                body.append(line)
            continue
        if number == current:
            continue  # Repeated heading or running page label.
        # A backwards jump usually marks the transition from contents to the body.
        if current and int(number.rstrip("ABC")) >= int(current.rstrip("ABC")):
            if any(not part.isdigit() for part in body):
                sections[f"Item {current}"] = "\n\n".join(body)
        current = number if pattern and title else None
        body = []

    # An unbounded tail could include the rest of the filing.
    if not sections:
        raise ValueError("No complete supported 10-K sections found.")
    return sections


def _passages(text: str, limit: int, overlap: int) -> Iterator[tuple[int, str]]:
    """Prefer a paragraph or sentence end in the last third of each word window."""
    words = list(re.finditer(r"\S+", text))

    def boundary(pos: int) -> int:
        if "\n" in text[words[pos - 1].end() : words[pos].start()]:
            return 2
        return int(words[pos - 1].group().endswith((".", "!", "?")))

    start = 0
    while start < len(words):
        end = min(start + limit, len(words))
        if end < len(words):
            end = max(range(end, start + 2 * limit // 3, -1), key=boundary)
        yield start, text[words[start].start() : words[end - 1].end()]
        if end == len(words):
            break
        start = end - overlap


class DocumentPipeline:
    def __init__(self, max_words: int = 450, overlap: int = 30) -> None:
        if max_words < 1 or not 0 <= overlap <= max_words // 3:
            raise ValueError("Overlap must be between zero and one third of a positive word limit.")
        self.max_words = max_words
        self.overlap = overlap

    def process(self, document: FilingDocument) -> list[DocumentChunk]:
        if document.filing.form != "10-K":
            raise ValueError("Only original 10-K documents are supported.")
        chunks = []
        for section, text in extract_sections(document.html).items():
            passages = _passages(text, self.max_words, self.overlap)
            for index, (start, passage) in enumerate(passages):
                chunks.append(
                    DocumentChunk(
                        filing=document.filing,
                        section=section,
                        index=index,
                        start_word=start,
                        text=passage,
                    )
                )
        return chunks
