from __future__ import annotations

import mimetypes
import re
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import quote, urlencode

import requests

from ...core.authentication import require_bearer
from ...core.dates import DateInput, to_fiscal_date_int
from ...core.payloads import as_dict, boolean_param, extract_entities, non_negative_int, positive_int


class DocumentError(ValueError):
    """Invalid document input or an unexpected API response."""


class DocumentUploadUncertain(RuntimeError):
    """A submission might have succeeded. Check the target before any retry."""


@dataclass(frozen=True)
class DocumentUploadResult:
    """Acknowledgement for one submitted file, not a bookkeeping result."""

    fiscal_id: str
    relation_type: Literal["LedgerLine", "Voucher", "ResourceInbox"]
    relation_id: int
    assigned_id: int


@dataclass
class DocumentWorkflow:
    """Bearer-only document reads and explicit attachment uploads."""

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
        ledger_line_id: int | None = None,
        page: int = 0, page_size: int = 50, show_deactivated: bool = False,
    ) -> dict[str, Any]:
        """Search the fiscal document library or attachments on one voucher or ledger line."""
        options = self._page_options(page, page_size, show_deactivated)
        if query_string is not None and not isinstance(query_string, str):
            raise ValueError("query_string must be text")
        if isinstance(date_from, bool) or isinstance(date_to, bool):
            raise ValueError("Expected fiscal dates")
        start = to_fiscal_date_int(date_from) if date_from is not None else None
        end = to_fiscal_date_int(date_to) if date_to is not None else None
        if start is not None and end is not None and start > end:
            raise ValueError("date_from must not exceed date_to")
        if voucher_id is not None and ledger_line_id is not None:
            raise DocumentError("Choose either voucher_id or ledger_line_id")
        if voucher_id is not None:
            payload = self._client.document.api_document__get_by_type_get__api__fiscal_fiscal_id_type_parent_id__document(
                type="Voucher", parent_id=positive_int(voucher_id, "voucher_id"),
                query_string=query_string, date_from=start, date_to=end, **options,
            )
            return self._page(payload, page_size)

        # The Xena library and ledger-line screens use unprefixed paging keys.
        fiscal = quote(self._fiscal_id, safe="")
        parent = ""
        if ledger_line_id is not None:
            parent = f"LedgerLine/{positive_int(ledger_line_id, 'ledger_line_id')}/"
        base = self._client.BASE_URL.rstrip("/")
        with self._client.session.get(
            f"{base}/Api/Fiscal/{fiscal}/{parent}Document",
            params={
                "queryString": query_string, "dateFrom": start, "dateTo": end,
                "page": page, "pageSize": page_size, "forceNoPaging": "false",
                "showDeactivated": boolean_param(show_deactivated, "show_deactivated"),
            },
            timeout=30, allow_redirects=False,
        ) as response:
            response.raise_for_status()
            if response.status_code != 200:
                raise DocumentError("Unexpected document search status")
            return self._page(response.json(), page_size)

    def upload_to_ledger_line(
        self, ledger_line_id: int, *, filename: str, content: bytes,
        document_folder_id: int | None = None,
    ) -> DocumentUploadResult:
        """Attach one file to an existing journal line without posting the journal."""
        return self._upload("LedgerLine", ledger_line_id, filename, content, document_folder_id)

    def upload_to_voucher(
        self, voucher_id: int, *, filename: str, content: bytes,
        document_folder_id: int | None = None,
    ) -> DocumentUploadResult:
        """Attach one file using an internal voucher ID, not the displayed number."""
        return self._upload("Voucher", voucher_id, filename, content, document_folder_id)

    def upload_to_inbox(
        self, resource_id: int, *, filename: str, content: bytes,
        document_folder_id: int | None = None,
    ) -> DocumentUploadResult:
        """Deliver one file to the given resource's inbox without booking anything."""
        return self._upload("ResourceInbox", resource_id, filename, content, document_folder_id)

    def _upload(
        self, relation: Literal["LedgerLine", "Voucher", "ResourceInbox"],
        target: int, filename: str, content: bytes, folder: int | None,
    ) -> DocumentUploadResult:
        positive_int(target, "relation_id")
        if folder is not None:
            positive_int(folder, "document_folder_id")
        if (not isinstance(filename, str) or not filename.strip() or filename in {".", ".."}
                or re.search(r'[\\/":\x00-\x1f\x7f]', filename)):
            raise DocumentError("Provide a plain filename without a path or control characters")
        if not isinstance(content, bytes) or not content:
            raise DocumentError("Provide non-empty file bytes")
        base = self._client.BASE_URL.rstrip("/")
        if base != "https://my.xena.biz" or self._fiscal_id in {"", ".", ".."}:
            raise DocumentError("Unexpected Xena upload destination")
        if str(getattr(self._client, "fiscal_id", self._fiscal_id)) != self._fiscal_id:
            raise DocumentError("Fiscal context changed")
        require_bearer(self._client)
        fiscal = quote(self._fiscal_id, safe="")
        url = f"{base}/Api/Blob/Fiscal/{fiscal}/{relation}/{target}"
        media = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        uncertain = "Upload outcome unknown. Check the destination before retrying."
        try:
            with self._client.session.post(
                url, params={"documentFolderId": "" if folder is None else folder},
                # Remove the session JSON default only on this request. requests adds the boundary.
                headers={"Content-Type": None},
                files={"files[]": (filename, content, media)},
                allow_redirects=False, timeout=60,
            ) as response:
                if response.status_code != 200:
                    raise DocumentUploadUncertain(f"HTTP {response.status_code}. {uncertain}")
                results = response.json()
        except (requests.RequestException, ValueError):
            raise DocumentUploadUncertain(uncertain) from None
        if not isinstance(results, list) or len(results) != 1 or not isinstance(results[0], dict):
            raise DocumentUploadUncertain(uncertain)
        result = results[0]
        assigned = result.get("AssignedId")
        if (result.get("Success") is not True or result.get("StatusCode") != 200
                or result.get("Errors") not in (None, [], {})
                or type(assigned) is not int or assigned <= 0):
            raise DocumentUploadUncertain(uncertain)
        return DocumentUploadResult(self._fiscal_id, relation, target, assigned)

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
