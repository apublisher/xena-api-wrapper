from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlencode

from ...core.authentication import require_bearer
from ...core.dates import DateInput, to_fiscal_date_int
from ...core.payloads import as_dict, boolean_param, extract_entities, non_negative_int, positive_int


class DocumentError(ValueError):
    """Invalid document input or an unexpected API response."""


@dataclass
class DocumentWorkflow:
    """Bearer-only document metadata and preview URL helpers."""

    _client: Any
    _fiscal_id: str

    def _page_options(self, page: int, page_size: int, show_deactivated: bool) -> dict[str, Any]:
        require_bearer(self._client)
        boolean_param(show_deactivated, "show_deactivated")
        return {
            "fiscal_id": self._fiscal_id,
            "list_options_page": non_negative_int(page, "page"),
            "list_options_page_size": positive_int(page_size, "page_size"),
            "list_options_force_no_paging": False,
            "list_options_show_deactivated": show_deactivated,
            "timeout": 30,
            "allow_redirects": False,
        }

    @staticmethod
    def _page(payload: Any, page_size: int) -> dict[str, Any]:
        data = as_dict(payload, DocumentError, "Document page")
        rows = extract_entities(data, DocumentError, "Document page")
        if len(rows) > page_size:
            raise DocumentError("Document page exceeds the requested page size")
        if "Count" in data and (type(data["Count"]) is not int or data["Count"] < 0):
            raise DocumentError("Invalid document count")
        return data

    def search(
        self, *, query_string: str | None = None, date_from: DateInput | None = None,
        date_to: DateInput | None = None, voucher_id: int | None = None,
        page: int = 0, page_size: int = 50, show_deactivated: bool = False,
    ) -> dict[str, Any]:
        """Search the fiscal document library or only attachments on one voucher."""
        options = self._page_options(page, page_size, show_deactivated)
        if query_string is not None and not isinstance(query_string, str):
            raise ValueError("query_string must be text")
        if isinstance(date_from, bool) or isinstance(date_to, bool):
            raise ValueError("Expected fiscal dates")
        start = to_fiscal_date_int(date_from) if date_from is not None else None
        end = to_fiscal_date_int(date_to) if date_to is not None else None
        if start is not None and end is not None and start > end:
            raise ValueError("date_from must not exceed date_to")
        options.update(query_string=query_string, date_from=start, date_to=end)
        api = self._client.document
        if voucher_id is None:
            payload = api.api_document__get_get__api__fiscal_fiscal_id__document(**options)
        else:
            payload = api.api_document__get_by_type_get__api__fiscal_fiscal_id_type_parent_id__document(
                type="Voucher", parent_id=positive_int(voucher_id, "voucher_id"), **options,
            )
        return self._page(payload, page_size)

    def get_relations(
        self, document_id: int, *, page: int = 0, page_size: int = 50,
        show_deactivated: bool = False,
    ) -> dict[str, Any]:
        """Return one page of current links for a document in the active fiscal context."""
        options = self._page_options(page, page_size, show_deactivated)
        payload = self._client.document.api_document__get_relation_get__api__fiscal_fiscal_id__document_id__relation(
            id=positive_int(document_id, "document_id"), **options,
        )
        return self._page(payload, page_size)

    def get_by_id(self, document_id: int) -> dict[str, Any]:
        require_bearer(self._client)
        positive_int(document_id, "document_id")
        return as_dict(
            self._client.document.api_document__get_get__api__fiscal_fiscal_id__document_id(
                id=document_id, fiscal_id=self._fiscal_id, timeout=30,
            ),
            DocumentError, "Document",
        )

    def get_last_version(self, document_id: int) -> dict[str, Any]:
        require_bearer(self._client)
        positive_int(document_id, "document_id")
        return as_dict(
            self._client.document.api_document__get_last_version_get__api__fiscal_fiscal_id__document__document_id__last_version(
                id=document_id, fiscal_id=self._fiscal_id, timeout=30,
            ),
            DocumentError, "Document version",
        )

    def get_preview_url(
        self, document_version_id: int, *, width: int = 1000, page: int = 1,
    ) -> str:
        """Return a sensitive, short-lived URL. Never log or persist it.

        Page numbering starts at one, matching captured Xena preview requests.
        The token is read from current session authentication on every call.
        """
        token = require_bearer(self._client)
        positive_int(document_version_id, "document_version_id")
        positive_int(width, "width")
        positive_int(page, "page")
        fiscal_id = quote(self._fiscal_id, safe="")
        query = urlencode({"width": width, "page": page, "access_token": token})
        return (
            f"{self._client.BASE_URL.rstrip('/')}/Api/Blob/Fiscal/{fiscal_id}"
            f"/ScaledImage/{document_version_id}?{query}"
        )

    def get_preview_url_for_document(
        self, document_id: int, *, width: int = 1000, page: int = 1,
    ) -> str:
        version = self.get_last_version(document_id)
        version_id = version.get("Id")
        if not isinstance(version_id, int) or isinstance(version_id, bool) or version_id <= 0:
            raise DocumentError("Document version response is missing a positive integer Id")
        return self.get_preview_url(version_id, width=width, page=page)
