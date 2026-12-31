"""On-demand search of the one eligible filing selected for this analysis."""

import json
import logging

from pydantic import BaseModel, Field, ValidationError

from app.models.schemas import AnalysisContext, RetrievalReport
from app.observations import current_run
from app.rag.embeddings import EmbeddingError
from app.rag.ingestion import IndexingError, IngestionResult, ingest_document
from app.rag.retriever import QdrantRetriever, RetrievalError
from app.tools.sec_edgar import FilingDocument

logger = logging.getLogger(__name__)
MAX_SEARCHES = 2
MAX_PASSAGES = 3


class DocumentQuery(BaseModel, extra="forbid", str_strip_whitespace=True):
    query: str = Field(min_length=1, max_length=500)


DOCUMENT_TOOL = {
    "type": "function",
    "name": "search_company_documents",
    "description": "Search the selected annual filing for business drivers, risks or management explanations. Ask a focused natural-language question. Matches may be irrelevant.",
    "strict": True,
    "parameters": DocumentQuery.model_json_schema(),
}


class DocumentSearch:
    def __init__(self, context: AnalysisContext, document: FilingDocument | None):
        self.report = RetrievalReport()
        self.index: IngestionResult | None = None
        self.queries: set[str] = set()
        self.document = document
        self.fiscal_year: int | None = None
        self.failure: str | None = None
        cover = context.instrument_verification
        if (
            not document
            or not context.instrument
            or not cover
            or not cover.evidence
            or cover.status != "confirmed"
            or document.filing.form != "10-K"
            or document.filing.cik != context.company.cik
            or document.filing.accession_number != cover.evidence.accession_number
            or document.filing.url != cover.evidence.url
            or document.filing.filed_on != cover.evidence.filed_on
        ):
            self.document = None
            self.report.limitations.append("filing_unavailable")
            return

        # A fiscal label can differ from both the filing and period-end calendar years.
        filing = document.filing
        years = {
            fact.fiscal_year
            for fact in context.financial_facts
            if fact.period_end == filing.report_date
            and fact.evidence.accession_number == filing.accession_number
            and fact.evidence.url == filing.url
            and fact.evidence.filed_on == filing.filed_on
        }
        if len(years) == 1:
            self.fiscal_year = years.pop()

    def _error(self, code: str) -> str:
        if code not in self.report.limitations:
            self.report.limitations.append(code)
        logger.info("Document search failed name=search_company_documents code=%s", code)
        return json.dumps({"error": code})

    def execute(self, arguments: str) -> str:
        if self.report.calls >= MAX_SEARCHES:
            return self._error("search_limit")
        self.report.calls += 1
        try:
            query = DocumentQuery.model_validate_json(arguments).query
        except ValidationError:
            return self._error("invalid_arguments")
        if trace := current_run.get():
            record = {"query": query, "executed": False, "passages": []}
            trace.searches.append(record)
        if self.failure or not self.document:
            return self._error(self.failure or "filing_unavailable")
        key = " ".join(query.casefold().split())
        if key in self.queries:
            return json.dumps(
                {"status": "duplicate_query", "instruction": "Use the earlier result."}
            )
        self.queries.add(key)
        try:
            if self.index is None:
                self.index = ingest_document(self.document)
                self.report.index_reused = self.index.reused
                self.report.version = self.index.version
            if trace:
                record.update(executed=True, version=self.index.version, reused=self.index.reused)
            rows = QdrantRetriever().search(query, self.index, limit=MAX_PASSAGES)
        except (EmbeddingError, RetrievalError, IndexingError) as exc:
            self.failure = "index_unavailable" if isinstance(exc, IndexingError) else exc.code
            return self._error(self.failure)
        if not rows:
            return self._error("no_matches")
        filing = self.document.filing
        if any(row.filing != filing for row in rows):
            return self._error("filing_mismatch")
        if trace:
            record["passages"] = [
                {
                    "rank": rank,
                    **row.model_dump(
                        mode="json", include={"score", "section", "text", "evidence", "filing"}
                    ),
                }
                for rank, row in enumerate(rows, 1)
            ]
        passages = []
        for row in rows:
            evidence = row.evidence
            if evidence not in self.report.sources:
                self.report.sources.append(evidence)
            passages.append(
                {
                    "section": row.section,
                    "locator": evidence.locator,
                    "evidence_id": evidence.evidence_id,
                    "text": row.text,
                }
            )
        metadata = filing.model_dump(mode="json")
        metadata["fiscal_year"] = self.fiscal_year
        return json.dumps({"filing": metadata, "passages": passages})
