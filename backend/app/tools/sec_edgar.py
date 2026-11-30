"""SEC EDGAR interface.

Filings will be fetched later with the configured user agent. Importing
this module does not contact the SEC.
"""

from pydantic import BaseModel

from app.config import get_settings


class FilingReference(BaseModel):
    subject: str
    form: str
    url: str | None = None


class SecEdgarClient:
    """Placeholder client for company filings."""

    def __init__(self, user_agent: str | None = None) -> None:
        self.user_agent = user_agent if user_agent is not None else get_settings().sec_user_agent

    def list_filings(self, subject: str) -> list[FilingReference]:
        raise NotImplementedError("SEC EDGAR retrieval is not implemented yet.")
