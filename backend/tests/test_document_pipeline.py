"""Synthetic fragments mirror SEC inline XBRL, layout tables and split spans."""

import pytest

from app.rag.pipeline import DocumentPipeline, extract_sections
from app.tools.sec_edgar import FilingDocument, FilingReference

FILING = FilingReference(
    cik="0000320193",
    form="10-K",
    accession_number="0000320193-24-000123",
    filed_on="2024-11-01",
    report_date="2024-09-28",
    url="https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm",
)
HTML = """
<table>
<tr><td><a href="#b">Item 1.</a></td><td>Business</td><td>3</td></tr>
<tr><td>Item 1A.</td><td>Risk Factors</td><td>5</td></tr>
<tr><td>Item 7.</td><td>Management's Discussion and Analysis</td><td>19</td></tr>
</table>
<div id="b"><span>ITEM 1. B</span><span>USINESS</span></div>
<ix:header>Metadata</ix:header><ix:hidden>Unpublished</ix:hidden>
<p hidden>Hidden</p><p style="display: none"><b>Hidden</b></p>
<div aria-hidden="true">Hidden</div><script>Item 1A. Risk Factors</script>
<p>Our <ix:nonnumeric>products</ix:nonnumeric> include software.</p>
<div>Example Inc. | 2024 Form 10-K | 3</div>
<h2>Item 1. Business</h2><p>Our products include software.</p>
<table><tr><td>Markets</td><td><p>12</p></td></tr></table>
<h2>Item 1A.</h2><div>Risk</div><div>Factors</div>
<p>Supply may be disrupted.</p><div>Page 4 of 50</div>
<div>Item 1A</div><p>Costs may rise.</p>
<h2>Item 1B. Unresolved Staff Comments</h2><p>Excluded.</p>
<h2>Item 7 — Management’s Discussion and Analysis</h2>
<p>Sales increased.</p><div><span>30</span></div>
<div>Item 7A. Market Risk</div><p>Excluded.</p>
<div>Item 8. Financial Statements</div><p>Excluded.</p>
"""


def test_visible_text_and_section_boundaries():
    assert extract_sections(HTML) == {
        "Item 1": "Our products include software.\n\nMarkets 12",
        "Item 1A": "Supply may be disrupted.\n\nCosts may rise.",
        "Item 7": "Sales increased.",
    }


@pytest.mark.parametrize(
    "reference",
    [
        "Item 1A describes the risks we face.",
        "Item 1A, “Risk Factors,” provides more details.",
        'Item 1A: "Risk Factors" discusses supply disruptions',
        "Item 1A. Risk Factors are discussed below.",
        "Item 7 (Management’s Discussion and Analysis) provides context.",
        "Item 8, “Financial Statements,” includes the balances.",
    ],
)
def test_item_reference_in_prose_does_not_end_business(reference):
    html = f"""<h2>Item 1. Business</h2><p>Overview.</p>
    <p>{reference}</p><p>We manufacture components.</p>
    <h2>Item 1A. Risk Factors</h2><p>Supply risk.</p><h2>Item 1B. Comments.</h2>"""
    assert extract_sections(html) == {
        "Item 1": f"Overview.\n\n{reference}\n\nWe manufacture components.",
        "Item 1A": "Supply risk.",
    }


def test_missing_sections_and_alternative_end_marker():
    html = """<div>Item</div><div>7.</div>
    <p>Management's Discussion &amp; Analysis of Financial Condition and Results of Operations</p>
    <p>Results</p><p>Margins fell.</p><h2>Item 8</h2><p>Statements</p>"""
    assert extract_sections(html) == {"Item 7": "Results\n\nMargins fell."}


def test_linked_reference_and_lowercase_closing_heading():
    html = """<h2>Item 1. Business</h2>
    <p><a href="#risks">Item 1A</a>, “Risk Factors,” provides more details.</p>
    <h2>Item 2. properties</h2><p>Excluded.</p>"""
    assert extract_sections(html) == {"Item 1": "Item 1A, “Risk Factors,” provides more details."}


def test_contents_without_page_numbers_and_layout_table():
    html = """<h3>Item 7. Management's Discussion and Analysis</h3>
    <p>Cover material</p><h3>Item 1. Business</h3>
    <table><tr><td><p>Overview</p><p>Item 1A of this filing describes risks.</p></td></tr></table>
    <h3>Item 2. Properties</h3>"""
    assert extract_sections(html) == {
        "Item 1": "Overview\n\nItem 1A of this filing describes risks."
    }


@pytest.mark.parametrize(
    "html",
    [
        "",
        "<html>Access denied",
        "<p>Item 1. Business</p><p>Unbounded tail</p>",
        HTML.split("</table>")[0],
        "<div>Item 1. Business</div><div>Item 2. Properties</div>",
    ],
)
def test_no_complete_section_is_explicit(html):
    with pytest.raises(ValueError, match="No complete"):
        extract_sections(html)


def test_quarterly_filings_are_out_of_scope():
    quarterly = FILING.model_copy(update={"form": "10-Q"})
    with pytest.raises(ValueError, match="10-K"):
        DocumentPipeline().process(FilingDocument(filing=quarterly, html=HTML))


def test_long_paragraph_order_overlap_and_sources():
    words = [f"word{i}" for i in range(1080)]
    document = FilingDocument(filing=FILING, html=HTML.replace("Sales increased.", " ".join(words)))
    chunks = DocumentPipeline().process(document)
    assert chunks == DocumentPipeline().process(document)
    assert [c.section for c in chunks] == ["Item 1", "Item 1A", "Item 7", "Item 7", "Item 7"]
    assert [c.index for c in chunks] == [0, 0, 0, 1, 2]
    assert [c.start_word for c in chunks[2:]] == [0, 420, 840]
    assert len({c.chunk_id for c in chunks}) == len(chunks)
    assert len({c.evidence.evidence_id for c in chunks}) == len(chunks)
    for c in chunks[2:]:
        assert c.text.split() == words[c.start_word : c.start_word + 450]
        assert c.filing == FILING
        assert c.evidence.url == FILING.url
        assert c.evidence.filed_on == FILING.filed_on
        assert c.evidence.accession_number == FILING.accession_number
    assert chunks[3].evidence.locator == "10-K · Item 7 · words 421–870"
    changed = document.model_copy(update={"html": document.html.replace("word0 ", "new ")})
    assert DocumentPipeline().process(changed)[2].chunk_id != chunks[2].chunk_id


@pytest.mark.parametrize("break_at", ["</p><p>", ". "])
def test_prefer_paragraph_or_sentence_break(break_at):
    html = HTML.replace(
        "Sales increased.", "one two three four five" + break_at + "six seven eight"
    )
    chunks = DocumentPipeline(max_words=6, overlap=0).process(
        FilingDocument(filing=FILING, html=html)
    )
    assert chunks[-2].text.rstrip(".") == "one two three four five"
    assert chunks[-1].text == "six seven eight"


def test_invalid_overlap_cannot_stall_chunking():
    with pytest.raises(ValueError):
        DocumentPipeline(max_words=5, overlap=5)
