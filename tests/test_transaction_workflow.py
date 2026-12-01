from __future__ import annotations

import json
import unittest
from datetime import date, datetime, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import requests
from xena_api_wrappers import XenaApiWrapper
from xena_api_wrappers.workflows.finance.transaction import (
    TransactionError,
    TransactionWorkflow,
    VoucherAmbiguousError,
    VoucherNotFoundError,
)


class _FakeFinance:
    def api_voucher__get_get__api__fiscal_fiscal_id__voucher(
        self,
        fiscal_id: str,
        options_query_string: str | None = None,
        options_responsible_id: int | None = None,
        options_voucher_number_from: int | None = None,
        options_voucher_number_to: int | None = None,
        options_fiscal_date_from: int | None = None,
        options_fiscal_date_to: int | None = None,
        options_amount_from: float | None = None,
        options_amount_to: float | None = None,
        options_show_deactivated: bool | None = None,
        options_page: int | None = None,
        options_page_size: int | None = None,
        options_force_no_paging: bool | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        _ = kwargs
        _ = fiscal_id
        _ = options_query_string
        _ = options_responsible_id
        _ = options_fiscal_date_from
        _ = options_fiscal_date_to
        _ = options_amount_from
        _ = options_amount_to
        _ = options_show_deactivated
        _ = options_page
        _ = options_page_size
        _ = options_force_no_paging

        if options_voucher_number_from == 99999 and options_voucher_number_to == 99999:
            return {"Count": 0, "Entities": []}
        if options_voucher_number_from == 11111 and options_voucher_number_to == 11111:
            return {
                "Count": 2,
                "Entities": [
                    {"Id": 1, "VoucherNumber": 11111},
                    {"Id": 2, "VoucherNumber": 11111},
                ],
            }

        return {
            "Count": 1,
            "Entities": [
                {"Id": 3020754351, "VoucherNumber": options_voucher_number_from},
            ],
        }

    def api_voucher__get_transactions_by_voucher_get__api__fiscal_fiscal_id__voucher_id__transaction(
        self,
        id: int,
        fiscal_id: str,
        list_options_show_deactivated: bool | None = None,
        list_options_page: int | None = None,
        list_options_page_size: int | None = None,
        list_options_force_no_paging: bool | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        _ = kwargs
        _ = fiscal_id
        _ = list_options_show_deactivated
        _ = list_options_page
        _ = list_options_page_size
        _ = list_options_force_no_paging
        return {"Count": 1, "Entities": [{"Id": 3020754631, "VoucherId": id}]}

    def api_transaction__get_ledger_post_by_transaction_get__api__fiscal_fiscal_id__transaction_id__ledger_post(
        self,
        id: int,
        fiscal_id: str,
        list_options_show_deactivated: bool | None = None,
        list_options_page: int | None = None,
        list_options_page_size: int | None = None,
        list_options_force_no_paging: bool | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        _ = kwargs
        _ = fiscal_id
        _ = list_options_show_deactivated
        _ = list_options_page
        _ = list_options_page_size
        _ = list_options_force_no_paging
        return {"Count": 2, "Entities": [{"TransactionId": id, "Type": "Ledger"}]}

    def api_transaction__get_partner_post_by_transaction_get__api__fiscal_fiscal_id__transaction_id__partner_post(
        self,
        id: int,
        fiscal_id: str,
        list_options_show_deactivated: bool | None = None,
        list_options_page: int | None = None,
        list_options_page_size: int | None = None,
        list_options_force_no_paging: bool | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        _ = kwargs
        _ = fiscal_id
        _ = id
        _ = list_options_show_deactivated
        _ = list_options_page
        _ = list_options_page_size
        _ = list_options_force_no_paging
        return {"Count": 0, "Entities": []}

    def api_transaction__get_article_post_by_transaction_get__api__fiscal_fiscal_id__transaction_id__article_post(
        self,
        id: int,
        fiscal_id: str,
        list_options_show_deactivated: bool | None = None,
        list_options_page: int | None = None,
        list_options_page_size: int | None = None,
        list_options_force_no_paging: bool | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        _ = kwargs
        _ = fiscal_id
        _ = id
        _ = list_options_show_deactivated
        _ = list_options_page
        _ = list_options_page_size
        _ = list_options_force_no_paging
        return {"Count": 0, "Entities": []}


class TransactionWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        client = SimpleNamespace(finance=_FakeFinance())
        self.workflow = TransactionWorkflow(client, "104779")

    def test_get_transactions_by_voucher(self) -> None:
        payload = self.workflow.get_transactions_by_voucher(3020754351)
        self.assertEqual(payload["Count"], 1)
        self.assertEqual(payload["Entities"][0]["Id"], 3020754631)

    def test_get_voucher_by_number(self) -> None:
        voucher = self.workflow.get_voucher_by_number(15316)
        self.assertEqual(voucher["Id"], 3020754351)

    def test_get_voucher_id_by_number(self) -> None:
        voucher_id = self.workflow.get_voucher_id_by_number(15316)
        self.assertEqual(voucher_id, 3020754351)

    def test_get_transactions_by_voucher_number(self) -> None:
        payload = self.workflow.get_transactions_by_voucher_number(15316)
        self.assertEqual(payload["Count"], 1)
        self.assertEqual(payload["Entities"][0]["VoucherId"], 3020754351)

    def test_get_voucher_by_number_not_found(self) -> None:
        with self.assertRaises(VoucherNotFoundError):
            self.workflow.get_voucher_by_number(99999)

    def test_get_voucher_by_number_ambiguous(self) -> None:
        with self.assertRaises(VoucherAmbiguousError):
            self.workflow.get_voucher_by_number(11111)

    def test_get_posting_details_returns_all_post_types(self) -> None:
        payload = self.workflow.get_posting_details(3020754631)
        self.assertEqual(payload["transaction_id"], 3020754631)
        self.assertEqual(payload["ledger_post"]["Count"], 2)
        self.assertEqual(payload["partner_post"]["Count"], 0)
        self.assertEqual(payload["article_post"]["Count"], 0)

    def test_get_posting_details_by_voucher(self) -> None:
        payload = self.workflow.get_posting_details_by_voucher(3020754351)
        self.assertEqual(len(payload), 1)
        self.assertEqual(payload[0]["transaction_id"], 3020754631)

    def test_get_posting_details_by_voucher_number(self) -> None:
        payload = self.workflow.get_posting_details_by_voucher_number(15316)
        self.assertEqual(len(payload), 1)
        self.assertEqual(payload[0]["transaction_id"], 3020754631)


class TransactionDateMoveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.wrapper = XenaApiWrapper(access_token="test-token", fiscal_id="103145")
        self.workflow = self.wrapper.transaction
        self.response = requests.Response()
        self.response.status_code = 200
        self.result: dict[str, Any] = {
            "Id": 3295403453,
            "Messages": [],
            "Success": True,
            "NewState": "Deactivated",
        }
        self.response._content = json.dumps(self.result).encode("utf-8")
        send_patch = patch.object(self.wrapper.client.session, "send", return_value=self.response)
        self.send = send_patch.start()
        self.addCleanup(send_patch.stop)

    def test_move_date_uses_captured_request_and_preserves_original_id(self) -> None:
        for value in (
            date(2026, 1, 2),
            datetime(2026, 1, 1, 23, 30, tzinfo=timezone.utc),
            "2026-01-02",
            "02.01.2026",
            20455,
        ):
            with self.subTest(value=value):
                self.send.reset_mock()
                result = self.workflow.move_date(3295403453, value)
                self.assertEqual(result, self.result)
                self.send.assert_called_once()
                request = self.send.call_args.args[0]
                self.assertEqual(request.method, "PUT")
                self.assertEqual(
                    request.url,
                    "https://my.xena.biz/Api/Fiscal/103145/Transaction/3295403453",
                )
                self.assertEqual(json.loads(request.body), {"newDate": 20455})
                self.assertEqual(request.headers["Content-Type"], "application/json")
                self.assertEqual(self.send.call_args.kwargs["timeout"], 30)

    def test_invalid_inputs_do_not_send_requests(self) -> None:
        invalid_ids: list[Any] = [0, -1, True, "3295403453", None]
        for transaction_id in invalid_ids:
            with self.subTest(transaction_id=transaction_id), self.assertRaises(ValueError):
                self.workflow.move_date(transaction_id, "2026-01-02")
        invalid_dates: list[Any] = [True, None, 20455.5, "", "2026-02-30", "not-a-date"]
        for new_date in invalid_dates:
            with self.subTest(new_date=new_date), self.assertRaises(ValueError):
                self.workflow.move_date(3295403453, new_date)
        self.send.assert_not_called()

    def test_business_failure_is_returned_unchanged(self) -> None:
        failure: dict[str, Any] = {
            "Success": False, "Errors": ["Period is closed"], "Messages": ["Rejected"],
        }
        self.response._content = json.dumps(failure).encode("utf-8")
        self.assertEqual(self.workflow.move_date(3295403453, "2026-01-02"), failure)
        self.send.assert_called_once()

    def test_malformed_result_raises_without_retry(self) -> None:
        invalid_results: list[Any] = [
            [], {}, {"Success": "true"}, {"Success": 1}, "unexpected response",
        ]
        for result in invalid_results:
            with self.subTest(result=result):
                self.send.reset_mock()
                self.response._content = json.dumps(result).encode("utf-8")
                with self.assertRaises(TransactionError):
                    self.workflow.move_date(3295403453, "2026-01-02")
                self.send.assert_called_once()

    def test_http_failure_propagates_without_retry(self) -> None:
        self.response.status_code = 400
        with self.assertRaises(requests.HTTPError):
            self.workflow.move_date(3295403453, "2026-01-02")
        self.send.assert_called_once()

    def test_timeout_propagates_without_retry(self) -> None:
        self.send.side_effect = requests.Timeout("Response not received")
        with self.assertRaises(requests.Timeout):
            self.workflow.move_date(3295403453, "2026-01-02")
        self.send.assert_called_once()


if __name__ == "__main__":
    unittest.main()