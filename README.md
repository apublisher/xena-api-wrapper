# xena-api-wrappers

Task-oriented Python wrappers built on top of `xena-client`.

## Design goals

- Tenant-agnostic core API.
- Runtime credentials supported as first-class input.
- Optional dotenv loading for local development.
- Business-oriented methods that combine multiple low-level API calls.

## Runtime compatibility

- Python: 3.10+
- Client dependency: `xena-client>=0.3.0` (API-key and OAuth access-token support).
- Primary runtime targets:
	- Windows development environments
	- Linux servers (for example Ubuntu 22)

## Typing and local validation

Workflow parameters and parsed results have type annotations. Raw Xena responses
and open-ended DTO fields intentionally retain `Any` or `dict[str, Any]` so callers
can access fields that are not modeled by the wrapper. Runtime input validation
is retained even when annotations already describe the expected type. The package
includes a PEP 561 `py.typed` marker so type checkers can use these annotations
when the wrapper is installed in another application.

Run the local regression suite with the Python environment containing the wrapper
and its dependencies:

```text
python -m unittest discover -s tests
```

## Date/time behavior

- Fiscal dates are handled as epoch-day integers (days since 1970-01-01), matching observed Xena API behavior.
- Supported date inputs in wrappers:
	- `date`
	- `datetime`
	- epoch-day `int`
	- ISO date/datetime string
	- Norwegian date format `DD.MM.YYYY`
- For timezone-aware `datetime`, values are converted to the configured business timezone before taking the local calendar date.
- This prevents date drift around midnight when caller timezone differs from business timezone.

## Quick start

```python
from xena_api_wrappers import XenaApiWrapper

wrapper = XenaApiWrapper(api_key="...", fiscal_id="...")
report = wrapper.ledger_group_data.get_balance_sheet(
	date_from="2026-01-01",
	date_to="2026-01-31",
)
```

## Bank import and reconciliation

`wrapper.reconciliation` separates an explicit bank import from reads of the
transactions already stored in Xena:

```python
wrapper = XenaApiWrapper.from_env(load_dotenv=True)
reconciliation = wrapper.reconciliation

# Read the bank contexts; each entity's Id is a bank_context_id, not a ledger tag Id.
contexts = reconciliation.get_bank_contexts()
for context in contexts["Entities"]:
    postings = reconciliation.get_bank_transactions(
        context["Id"], date_from="2026-01-01", date_to="2026-12-31",
    )
    for posting in postings["Entities"]:
        print(posting["Id"], posting["FiscalDateDays"], posting["Amount"])

# Explicitly ask Xena to fetch from ALL configured bank mappings in this fiscal.
# This is never performed by either of the read methods.
result = reconciliation.sync_bank_transactions()
```

Both read methods return the original `Count`/`Entities` envelope and preserve
unmodeled response fields. `get_bank_contexts` excludes default/template entries
(`include_defaults=False`): the API can return an entry with `Id=None` when
defaults are included, which is not an existing bank context.
`get_bank_transactions` reads stored history, not just
the latest import. Date filters are optional and use the standard date conversion.
`show_reconciled=True` is the default so the wrapper does not copy the UI's
unreconciled-only filter. To request a page, pass `force_no_paging=False`,
`page=0` (zero-based), and `page_size=100`; otherwise `ForceNoPaging` is requested.
Use stable posting IDs to track previously processed records in the consuming app.

`sync_bank_transactions` calls Xena's separate bank import service at
`https://xena-services-bankimport-api-v1-production.codezoo.io/mappings/actions/update`.
The observed UI uses a bearer token plus `x-fiscal-id`. The wrapper sends either
the current bearer token or `XenaAPIKey`, with no bank credentials, cookies,
automatic retries, redirects, or fallback between authentication modes.
An API-key attempt is not a guarantee of support: HTTP failures propagate as
`requests.HTTPError`, including status 401/403. A failure alone does not establish
whether OAuth, different permissions, or a valid bank connection is required.
Acceptance of consumer OAuth tokens by this service still needs a live test.
The sync result is the service's JSON response, or `None` for an empty success
body; it is not a count or list of newly imported transactions.

Login, token replacement, scheduling, and tracking processed postings belong to
the consuming app. Call `wrapper.set_access_token(new_token)` after externally
renewing an OAuth token. Bank-token storage/renewal remains outside this wrapper.
The sync timeout defaults to 60 seconds and can be overridden with `timeout=...`.
A timeout leaves the server-side outcome unknown: do not automatically replay
the import. Stored transaction reads remain independent of sync success.

Live API-key check on 2026-11-17: context discovery succeeded, but the tested
fiscal had no stored bank contexts. A single sync attempt returned HTTP 401 with
`WWW-Authenticate: Bearer`. The test fiscal differed from the browser capture;
non-empty history, live pagination, and consumer OAuth access remain to be
verified. The generated read parameters match the published Xena Swagger.
The next integration test can use an application-owned token:

```python
oauth_wrapper = XenaApiWrapper(access_token=access_token, fiscal_id=fiscal_id)
oauth_wrapper.reconciliation.sync_bank_transactions()
```

Version 1.10.0 adds document search and OAuth uploads to journal lines, posted vouchers and resource inboxes. Its runtime code matches the live-tested 1.10.0rc1 wheel.

## Search the document library (OAuth required)

Use a bearer wrapper bound to one fiscal context. Search returns the original
validated page, including Entities and any Count. Page numbers start at zero.
The document library and a user's registration inbox are separate lists.

```python
page = wrapper.document.search(
    query_string="invoice", date_from="2026-01-01", date_to="2026-01-31",
    page=0, page_size=50,
)
attachments = wrapper.document.search(voucher_id=123)
line_files = wrapper.document.search(ledger_line_id=789)
links = wrapper.document.get_relations(456)
```

Use the voucher ID, not the displayed voucher number. The optional date bounds
use fiscal epoch days. Verify the date field and matching semantics against the
Xena UI before drawing conclusions about missing documents. These calls only
read metadata. Uploads and new attachment links are outside these methods.

## Upload a document (OAuth required)

Each call sends **one file** to the active company. Use only an authorized
target and a plain filename. The wrapper sends bytes, never a local path.
Choose exactly one method for the intended destination.

| Method on wrapper.document | Identifier | Relation |
| --- | --- | --- |
| upload_to_inbox | resource_id | ResourceInbox |
| upload_to_ledger_line | ledger_line_id | LedgerLine |
| upload_to_voucher | voucher_id | Voucher |

Use internal Xena IDs. A resource ID identifies the destination inbox, not an
existing inbox item. A ledger line ID is distinct from a journal ID. A voucher
ID is distinct from its displayed number.

```python
from pathlib import Path
from xena_api_wrappers.workflows.document import DocumentUploadUncertain

file = Path("invoice.pdf")
try:
    receipt = wrapper.document.upload_to_inbox(
        resource_id=resource_id, filename=file.name, content=file.read_bytes(),
    )
except DocumentUploadUncertain:
    # Inspect the destination before deciding whether another submission is needed.
    raise
```

The result records fiscal_id, relation_type, relation_id and assigned_id.
Treat assigned_id as the server acknowledgement. Check the target independently
with registration_inbox.get_all(resource_id=...) or document.search with the
appropriate line or voucher ID, following pagination. Do not infer a document
version or an inbox item ID from the acknowledgement. No bookkeeping or summary
request is made. No automatic retry is performed by the wrapper. Do not configure
a custom transport to replay uploads.

On 2026-12-14 the 1.10.0rc1 wheel was exercised in an
isolated process with a host-managed OAuth session against live Xena.
All three targets accepted a single PDF as `files[]` with an empty
`documentFolderId=`. For each upload, the one-element response confirmed
success and AssignedId matched the document ID on independent readback.
The downloaded original matched the input SHA-256 for all three targets.
The unbooked journal line accepted an attachment without any posting or
summary call. The inbox acquired exactly one new active item.

Explicit folder selection, other file types and failure responses have
only been tested offline. Do not replay these live writes in automated tests.

## Document-based voucher registration (OAuth required)

The document-based workflow has three distinct entry points:

- `wrapper.registration_inbox`: resource-scoped list, filters and inbox items.
- `wrapper.voucher_registration`: preview header, cost lines, summary and explicit bookkeeping.
- `wrapper.document`: reusable document metadata, versions and preview URLs.

The inbox and registration workflows live in the existing bookkeeping area.
They are separate from `wrapper.voucher_draft`, which operates on Kassekladd journals.

All new registration and document operations require bearer authentication.
An API-key client raises the public `OAuthRequiredError` before making an API
request. Its `code` is `"oauth_required"` and `requires_oauth` is `True`, allowing
the calling application to propose OAuth login.
This is a conservative wrapper requirement for the new areas. The exact API-key
permissions and relationship between resource identity and OAuth identity have
not been verified. Existing API-key workflows retain their behavior.

```python
from xena_api_wrappers import OAuthRequiredError, XenaApiWrapper

# The application obtains the token through its own OAuth login.
wrapper = XenaApiWrapper(access_token=access_token, fiscal_id=fiscal_id)
registration = wrapper.voucher_registration
inbox = wrapper.registration_inbox

# resource_id is the responsible resource selected for the inbox, not fiscal_id.
payload = inbox.get_all(resource_id=resource_id, page=0, page_size=10)
items = inbox.get_entities(resource_id=resource_id)
item = inbox.get_by_id(inbox_id)
header = registration.get_for_inbox(inbox_id)
preview_id = header["Id"]
lines = registration.get_line_entities(preview_id)
summary = registration.get_summary(preview_id)

header = registration.update_fields(
    preview_id,
    fiscal_date="2026-10-01",
    pay_date="2026-10-15",
    SupplierInvoiceNumber="INV-123",
    PartnerId=supplier_id,
)

line = registration.create_line(preview_id)
line = registration.update_line_fields(
    line["Id"], Amount=800, LedgerTagId=ledger_tag_id, VatId=vat_id,
)
# Explicit deletion; never performed automatically.
registration.delete_line(line["Id"])

document = wrapper.document.get_by_id(item["DocumentId"])
version = wrapper.document.get_last_version(document["Id"])
preview_url = wrapper.document.get_preview_url(version["Id"], width=1000, page=1)
# preview_url contains the access token. Do not log or persist it.
```

Direct `update(preview_id, dto)` and `update_line(line_id, dto)` accept full DTOs
with matching `Id` and an integer `Version`. Field-update helpers read the current
DTO and merge changes, preserving unknown fields and the version. Omitted fields
are preserved; explicit `None` in API-named fields clears a value. Writes are not
automatically retried, and multi-call helpers are not atomic.
Field-update helpers reject replacement of identity, version and relation fields;
use an explicit full DTO for low-level control.

The inbox list keeps the `Count`/`Entities` envelope. `inbox.get_entities` and
`registration.get_line_entities` return entity lists. `is_new`, `is_parked` and
`is_all_approved` are independent optional filters; `None` omits a filter.
The default excludes parked items and uses paging. Reading does not explicitly
mark items read, change approval state or modify supplier defaults.
The initial `voucher_registration.get_all`, `get_entities` and `get_inbox_item`
entry points remain available as delegating compatibility shortcuts; inbox
transport and filters are implemented only in `registration_inbox`.

### Bookkeeping a saved preview

Bookkeeping is an explicit action, separate from draft editing. The application
decides when to execute it and can inspect `registration.get_summary(preview_id)`
first. `bookkeep` uses the generated client's `PUT /VoucherPreview/{id}/Bookkeep`
method without a request body, a readiness preflight or a follow-up lookup.

Duplicate supplier-invoice warnings were observed in
`summary["BookkeepingResult"]["Warnings"]`, as localized text identifying the
invoice number and an existing voucher number. The same response had empty
`Errors` and `IsReadyForBookkeeping: true`: readiness alone does not mean there
are no duplicate warnings. `get_summary` preserves these fields unchanged.
The application decides how to present warnings and whether to proceed;
the wrapper does not parse localized messages or automatically block bookkeeping.

```python
result = registration.bookkeep(preview_id)
if result["Success"]:
    # Refresh the application's inbox; the preview may no longer exist.
    pass
else:
    # HTTP 200 can still carry a business failure. Present the API details.
    errors = result.get("Errors", [])
    messages = result.get("Messages", [])
```

The full result is returned unchanged, including `Success`, `Errors`, `Messages`,
`StatusCode`, `AssignedId` and any additional fields. A missing or non-boolean
`Success` raises `VoucherRegistrationError`; `Success: false` is returned for the
application to handle. HTTP and transport errors propagate. The wrapper does not
retry: after a timeout, the outcome may be unknown, so verify it before attempting
another bookkeeping action.

The capture reported success with `AssignedId: -1`, followed by HTTP 404 when
reading the preview. Do not assume `AssignedId` is the final voucher ID or that the
preview remains readable. Final voucher lookup is not part of this operation.

Payment/settlement choices and difference lines remain intentionally
not exposed by this workflow. The underlying client remains available through
`wrapper.client`; the wrapper is not a security boundary around that client.

`XenaBearerCredentials(access_token=..., fiscal_id=...)` can also be supplied
through `credentials`. `from_env` accepts `ACCESS_TOKEN` with `FISCAL_ID`, including
the existing prefix/dotenv options. Setting both `ACCESS_TOKEN` and `API_KEY`
raises an error rather than silently choosing an authentication method.
Custom `client_factory` callables retain their two positional arguments: the
selected secret (API key or access token) and fiscal ID. A custom bearer factory
must configure an authenticated session.

Login/refresh is the caller's responsibility. `wrapper.set_access_token(new_token)`
updates the existing client and workflows after an external login/refresh.
The guard checks the current effective session authentication, not merely the
constructor argument. It does not validate token expiry or permissions offline;
server HTTP errors (including 401/403) propagate from the client for the application
to handle.

### Client gaps observed during capture

- `xena-client` 0.2.0 has no generated methods for
  `ResourceInboxDocumentRelation/ByResource` or `ResourceInboxDocumentRelation/{id}`.
  These two reads use its existing authenticated session with the captured query
  names, an explicit timeout and no redirect following.
- The generated scaled-image method uses `data.width`/`data.page`, whereas the
  observed UI uses `width`/`page`, and falls back to `response.text` for image data.
  The wrapper therefore exposes metadata and a correctly encoded preview URL;
  it does not use that method for binary document retrieval.

## Optional dotenv usage

Install optional support:

```bash
pip install -e .[dotenv]
```

Then:

```python
wrapper = XenaApiWrapper.from_env(load_dotenv=True)
```

## Fiscal period usage

```python
from xena_api_wrappers import XenaApiWrapper

wrapper = XenaApiWrapper.from_env(load_dotenv=True)

# Get full raw payload from /FiscalPeriod
all_periods = wrapper.fiscal_period.get_all()

# Safe lookup by full date (recommended)
period_id = wrapper.fiscal_period.get_id_by_date("15.01.2026")

# Convenience lookup by year description
period_2026_id = wrapper.fiscal_period.get_id_by_year("2026")
```

## Ledger group usage

```python
from xena_api_wrappers import XenaApiWrapper

wrapper = XenaApiWrapper.from_env(load_dotenv=True)

# Full raw payload from /LedgerTag/LedgerGroup
all_groups = wrapper.ledger_group.get_all()

# Value by localized text
income_value = wrapper.ledger_group.get_value_by_text("Resultatregnskap")

# Entity by value
asset_group = wrapper.ledger_group.get_by_value("Xena_Domain_Asset_Accounts")
```

## Ledger group data usage

```python
from xena_api_wrappers import XenaApiWrapper

wrapper = XenaApiWrapper.from_env(load_dotenv=True)

# Explicit mode: pass fiscal_period_id yourself.
period_id = wrapper.fiscal_period.get_id_by_date("2025-01-15")
income_january = wrapper.ledger_group_data.get_by_ledger_group(
	"Xena_Domain_Income_Accounts",
	fiscal_period_id=period_id,
	date_from="2025-01-01",
	date_to="2025-01-31",
)

# Convenience mode: fiscal_period_id is auto-resolved from date_from.
income_january_auto = wrapper.ledger_group_data.get_by_ledger_group(
	"Resultatregnskap",
	date_from="01.01.2025",
	date_to="31.01.2025",
)

# High-level helper for all three balance report groups in one call.
balance_sheet = wrapper.ledger_group_data.get_balance_sheet(
	date_from="2025-01-01",
	date_to="2025-01-31",
)
```

`get_balance_sheet(...)` returns a dict keyed by:
- `Xena_Domain_Income_Accounts`
- `Xena_Domain_Asset_Accounts`
- `Xena_Domain_Liability_Accounts`

## Ledger group detail usage (account level)

```python
from xena_api_wrappers import XenaApiWrapper

wrapper = XenaApiWrapper.from_env(load_dotenv=True)

# Step 1: Fetch summary rows for a top-level ledger group.
summary = wrapper.ledger_group_data.get_by_ledger_group(
	"Xena_Domain_Income_Accounts",
	date_from="2025-01-01",
	date_to="2025-12-31",
)

# Step 2: Pick one summary row Group value (example: Administration Costs).
ledger_account = "Xena_Domain_Income_Accounts_Administration_Costs"

# Step 3: Fetch account-level detail rows for that summary group.
detail = wrapper.ledger_group_data_detail.get_by_ledger_account(
	ledger_account,
	date_from="2025-01-01",
	date_to="2025-12-31",
)

# Or pass a summary row directly.
first_row = summary["Entities"][0]
detail_from_row = wrapper.ledger_group_data_detail.get_by_summary_group(
	first_row,
	date_from="2025-01-01",
	date_to="2025-12-31",
)
```

`ledger_group_data_detail` follows observed UI behavior:
- endpoint: `/Transaction/LedgerGroupDataDetail`
- `show_deactivated=True` by default
- `fiscal_period_id` optional; when omitted it is auto-resolved from `date_from`

## Practical account list helpers

```python
from xena_api_wrappers import XenaApiWrapper

wrapper = XenaApiWrapper.from_env(load_dotenv=True)

# Ledger account master ranges from /LedgerAccount.
all_accounts = wrapper.get_all_accounts()          # 1000-9999
balance_accounts = wrapper.get_balance_accounts()  # 1000-2999
result_accounts = wrapper.get_result_accounts()    # 3000-9999

# Account id lookup by account number.
account_1920_id = wrapper.ledger_account.get_id_by_account_number(1920)
```

These helpers read account master data and return rows sorted by `AccountNumber`.

If you want date-ranged report account rows (from LedgerGroupDataDetail), use:

```python
report_accounts = wrapper.get_all_report_accounts("2025-01-01", "2025-12-31")
report_balance_accounts = wrapper.get_balance_report_accounts("2025-01-01", "2025-12-31")
report_result_accounts = wrapper.get_result_report_accounts("2025-01-01", "2025-12-31")
```

## Ledger post usage (entries by account)

```python
from xena_api_wrappers import XenaApiWrapper

wrapper = XenaApiWrapper.from_env(load_dotenv=True)

# Account number or account-id string is accepted.
entries = wrapper.get_entries_by_account(
	"1920",
	"2025-01-01",
	"2025-12-31",
	include_running_totals=True,
	force_no_paging=False,
	page=0,
	page_size=100,
	show_deactivated=False,
)
```

This calls `/LedgerTag/{id}/LedgerPost` after resolving account `1920` to its ledger-tag id.

For voucher/transaction level details:

```python
# Note: get_transactions_by_voucher(...) expects voucher id, not voucher number.

# 1) Voucher -> transaction rows
transactions = wrapper.transaction.get_transactions_by_voucher(3020754351)

# If you have voucher number (for example 15316), resolve it first:
voucher = wrapper.transaction.get_voucher_by_number(15316)
voucher_id = wrapper.transaction.get_voucher_id_by_number(15316)
transactions_by_number = wrapper.transaction.get_transactions_by_voucher_number(15316)

# 2) Transaction -> all post types (always returned)
details = wrapper.transaction.get_posting_details(3020754631)
# details contains: ledger_post, partner_post, article_post

# 3) Convenience: voucher -> transaction ids -> full details
details_from_voucher = wrapper.transaction.get_posting_details_by_voucher(3020754351)
details_from_voucher_number = wrapper.transaction.get_posting_details_by_voucher_number(15316)
```

Wrapper-level facade methods are still available for compatibility:
- `wrapper.get_transactions_by_voucher(...)`
- `wrapper.get_posting_details(...)`
- `wrapper.get_posting_details_by_voucher(...)`

### Move a posted transaction to a new date

The finance transaction workflow can reverse and repost a transaction:

```python
result = wrapper.transaction.move_date(
    transaction_id=3295403453,
    new_date="2026-01-02",
)
if not result["Success"]:
    raise RuntimeError(f"Xena rejected the date move: {result}")

# Re-read the voucher when you need the resulting transactions.
transactions = wrapper.transaction.get_transactions_by_voucher(3295429820)
```

`move_date` takes a **transaction ID**, not a voucher ID or voucher number.
It accepts the date inputs documented above and sends
`PUT /Api/Fiscal/{fiscalId}/Transaction/{transactionId}` with only
`{"newDate": <epoch-day integer>}`. The captured example used `20455` for
2026-01-02.

Xena deactivates the original transaction, creates a reversal on its old date,
and creates a replacement on the new date. The full response is returned
unchanged; its `Id` is the **original** transaction ID, not the replacement ID.
The captured success response contained `Success: true`, `Messages: []` and
`NewState: "Deactivated"`. No replacement ID is inferred from the voucher list.

As with voucher bookkeeping, callers must inspect `Success`, `Errors` and
`Messages`: `Success: false` is returned unchanged. A malformed response raises
`TransactionError`; HTTP and transport errors propagate. The workflow performs
one write with no automatic retry or follow-up reads. After a timeout, inspect
the voucher before retrying because the write may already have completed.
The browser capture verified a simple transaction without partner, article or
VAT postings; closed-period and other business restrictions are left to Xena.

## Bookkeeping draft voucher usage (Kassekladd)

```python
from xena_api_wrappers import XenaApiWrapper

wrapper = XenaApiWrapper.from_env(load_dotenv=True)

# 1) Resolve draft ledger dynamically (avoid hardcoded names in calling code).
ledger_id = wrapper.get_voucher_draft_ledger_id_by_description("Bank2Xena")

# 2) List lines in selected draft ledger.
lines = wrapper.get_voucher_draft_lines(ledger_id, force_no_paging=True)

# 3) Create and update draft lines.
created = wrapper.create_voucher_draft_line(
	{
		"LedgerId": ledger_id,
		"FiscalDateDays": 20544,
		"VoucherNumber": None,
	}
)

updated = wrapper.update_voucher_draft_line(
	created["Id"],
	{
		"Id": created["Id"],
		"LedgerId": ledger_id,
		"Description": "Imported from bank statement",
	},
)

# 4) Preview summary/validation for selected lines.
summary = wrapper.preview_voucher_draft_summary(
	ledger_id,
	bookkeep_all=False,
	ledger_line_ids=[updated["Id"]],
)
```

The draft voucher workflow intentionally targets draft-safe operations and does not call the bookkeeping/approve endpoint.

Before any write, `create_lines_convenience` resolves every input date and
validates every row. All rows must belong to the same existing Xena fiscal
period; mixed periods and missing periods fail before any line or ledger update.
The check uses fiscal-period IDs, not calendar-year numbers.

Before each draft-line create or update, the workflow reads all active lines
in the target ledger. Every existing line must belong to the requested period.
This also applies to separate calls and partial updates. Lines with a
`VoucherId` are included: Xena can resolve that value against the ledger's
selected year, so it does not prove that the draft line is already booked.
Missing dates, unreadable responses and incomplete listings fail closed.
Moving an existing line to another period is rejected; use a separate ledger
or explicitly clear the draft through the caller's normal workflow.

Only after these checks does the workflow set the ledger's `FiscalPeriodId`
from the posting date if necessary. Existing settings and `Version` are
preserved, and the returned period must confirm the change. This prevents
the previously selected year from leaking into a new, empty draft.
A ledger/year pair is a bookkeeping context, not an isolated line container.

`create_line` / `create_voucher_draft_line` require an explicit integer
`FiscalDateDays`; `create_lines_convenience` accepts the usual `date` inputs.
Partial `update_line` calls resolve omitted ledger/date fields from the saved
line. Convenience rows share a voucher number within the validated period;
an explicitly supplied `voucher_number` is preserved.

Validation is not a transaction or a lock. API failures after writing starts
can leave earlier draft lines in place. Callers must serialize writers to the
same ledger; another writer can change it between the read and write.
These workflows never call bookkeeping/approve or reopen fiscal periods.

### Kassekladd partner payment with open-posting settlement

You can now capture unsettled candidate postings and attach the selected posting id(s)
directly on a draft partner-payment line.

```python
from xena_api_wrappers import XenaApiWrapper

wrapper = XenaApiWrapper.from_env(load_dotenv=True)
wrapper.set_voucher_draft_ledger_by_name("Finans")

# 1) Search unsettled postings used by Kassekladd partner-payment lookup.
#    context_type supports aliases: "customer" / "supplier".
suggestions = wrapper.get_voucher_draft_partner_payment_suggestions(
	"10008",                     # query string (partner number/name/invoice number)
	per_date="2026-03-31",      # balance date used by lookup
	context_type="customer",
	include_manual_payment=True,
	force_no_paging=True,
)

# 2) Pick target posting id from suggestions (example known id for voucher 100240).
selected_post_id = 2937818664

# 3) Create partner-payment draft line and attach settlement references.
result = wrapper.create_voucher_draft_lines_convenience(
	{
		"date": "2026-03-31",
		"type": "partnerpayment",
		"amount": 1859.38,
		"partner_number": 10008,
		"account": 1920,  # bank/account posting tag for partnerpayment
		"settled_partner_post_ids": [selected_post_id],
		"partial_settle_id": selected_post_id,
		"description": "Partnerbetaling: 10008",
	}
)
```

Important behavior:
- `partnerpayment` does not use `contra_account`; use `account` (for example `1920`).
- You must resolve unsettled posting id(s) first, then set them in `settled_partner_post_ids`.
- Amount is still the payment amount on the line, but settlement linkage is driven by posting id(s).
- Settlement linkage is persisted on the draft line (`SettledPartnerPosts` / `PartiallySettledPostId`),
  not as a separate immediate pay call during draft editing.

Additional helper:

```python
# If you already have a DTO and want to inject settlement references explicitly.
dto = wrapper.apply_voucher_draft_settled_partner_posts(
	dto={"LedgerLineType": "LedgerLineType_PartnerPayment"},
	settled_partner_post_ids=[2937818664],
	partial_settle_id=2937818664,
)
```

## Order invoice and distribution convenience

Use the high-level helper when you want one call for:
- create order
- invoice/bookkeep
- optional distribution (`none`, `email`, `ehf`)

```python
from xena_api_wrappers import XenaApiWrapper

wrapper = XenaApiWrapper.from_env(load_dotenv=True)

result = wrapper.create_and_send_invoice_simple(
	customer_account_number=10010,
	order_date="15.04.2026",
	our_reference="JW",
	your_reference="GB",
	gln_number="995361108",
	lines=[
		{
			"article_number": 1020,
			"quantity": 1,
			"price_each": 1,
		}
	],
	distribution="none",  # "none" | "email" | "ehf"
)

order_number = result["create"]["order"]["OrderNumber"]
```

Optional task-level fields in the same flow:

```python
result = wrapper.create_and_send_invoice_simple(
	customer_account_number=10010,
	order_date="15.04.2026",
	lines=[{"article_number": 1020, "quantity": 1, "price_each": 1}],
	task_description="Visible description in order details",
	task_details="Visible note in order details",
)
```

Email distribution:

```python
result = wrapper.create_and_send_invoice_simple(
	customer_account_number=10010,
	order_date="15.04.2026",
	lines=[{"article_number": 1020, "quantity": 1, "price_each": 1}],
	distribution="email",
	email_to_addresses="jarle@gj-system.no",  # optional if InvoiceEmail is already set on partner/order
)
```

EHF distribution (Norway default):

```python
result = wrapper.create_and_send_invoice_simple(
	customer_account_number=10010,
	order_date="15.04.2026",
	gln_number="995361108",  # optional if already present on partner/order
	lines=[{"article_number": 1020, "quantity": 1, "price_each": 1}],
	distribution="ehf",
)
```

Skip safety behavior:
- If `distribution="email"` and no email can be resolved, invoice is created but distribution is skipped.
- If `distribution="ehf"` and GLN is missing, invoice is created but distribution is skipped.

Auth mode note (important):
- In current tenant validation, EHF distribution works in API-key wrapper flow.
- Email send (`/Email/Send`) is currently not reliable with API-key auth and should be treated as unsupported in wrapper-only/API-key scenarios.
- Email sending can still work in authenticated browser/session context.

Check status in response:

```python
requested = result["distribution_requested"]
effective = result["distribution_effective"]
skip_reason = result["distribution_skipped_reason"]
```

When skipped:
- `distribution_requested` is the caller input (`email`/`ehf`)
- `distribution_effective` becomes `none`
- `distribution_skipped_reason` contains a human-readable reason

## Order details description/note mapping (release note: 2026-05-18)

Verified mapping for the order details UI block:
- Visible description maps to `OrderTask.Description`
- Visible note maps to `OrderTask.Details`

Order header fields are still supported and unchanged for compatibility:
- `Order.Description`
- `Order.DeliveryNote`
- `Order.InternalNote`
- `Order.PartnerNote`

New helper usage:

```python
# Resolve task(s)
tasks = wrapper.get_order_tasks_by_order(order_id=200274)
primary_task = wrapper.resolve_primary_order_task(order_id=200274)

# Update task directly
wrapper.update_order_task_fields(
	task_id=primary_task["Id"],
	description="Visible description",
	details="Visible note",
)

# Or update primary task by order id in one call
wrapper.update_primary_order_task_for_order(
	order_id=200274,
	description="Visible description",
	details="Visible note",
)
```

Conflict behavior on multi-task orders is explicit:
- `on_multiple="raise"` (default) prevents silent wrong-task updates.
- `on_multiple="first"` allows deterministic first-task fallback.

## Partner usage

```python
from xena_api_wrappers import XenaApiWrapper

wrapper = XenaApiWrapper.from_env(load_dotenv=True)

# Raw partner list payload with filters.
partners = wrapper.partner.get_all(
	query_string="acme",
	partner_context_type="Customer",
	show_deactivated=False,
	page=0,
	page_size=100,
)

# Convenience context filters.
customers = wrapper.partner.get_customers(query_string="acme")
suppliers = wrapper.partner.get_suppliers()
employees = wrapper.partner.get_employees()

# Entities helper (returns parsed list from response payload).
customer_entities = wrapper.partner.get_entities(partner_context_type="Customer")

# Lookups.
partner = wrapper.partner.get_by_id(123)
partner_by_account = wrapper.partner.get_by_account_number(1500)
context_types = wrapper.partner.get_context_types()
```

Wrapper-level facade methods are also available:
- `wrapper.get_partners(...)`
- `wrapper.get_partner_entities(...)`
- `wrapper.get_customers(...)`
- `wrapper.get_suppliers(...)`
- `wrapper.get_employees(...)`
- `wrapper.get_partner_context_types()`
- `wrapper.get_partner_by_id(...)`
- `wrapper.get_partner_by_account_number(...)`

Create/update and context helpers:

```python
# Raw partner create / update
created = wrapper.create_partner(
	{
		"ShortDescription": "API kundetest",
		"Address": {"Name": "API kundetest", "Zip": "5258", "CountryName": "NO"},
		"PartnerType": "xena_partnertype_company",
	}
)

updated = wrapper.update_partner(created["Id"], {"ShortDescription": "API kundetest (oppdatert)"})

# Add context to classify as customer/supplier
customer_context = wrapper.add_partner_context(
	created["Id"],
	"ContextType_Customer",
	invoice_email="apikunde@gj-system.no",
)

# One-call convenience creators
customer = wrapper.create_customer(
	name="API kundetest",
	postal_number="5258",
	street="Espelandsvegen 27",
	email="apikunde@gj-system.no",
)

supplier = wrapper.create_supplier(
	name="API leverandortest",
	postal_number="5258",
	email="apilev@gj-system.no",
)
```

For stricter payload control, prefer `PartnerDTO` / `PartnerAddressDTO` with `wrapper.partner.create(...)` and `wrapper.partner.update(...)`.
Raw dict payloads are still supported for full API coverage, but should only include fields accepted by Xena.

Partner ledger read helpers:

```python
# Direct partner-post query (maps to Transaction/Partner/{partnerId}/PartnerPost)
posts = wrapper.partner_ledger.get_posts(
	2247873100,
	context_type="customer",  # alias -> ContextType_Customer
	fiscal_date_from="2025-01-01",
	fiscal_date_to="2025-12-31",
	is_settled=False,
	post_type="invoice",  # alias -> PartnerPostType_CustomerInvoice
	is_parked=None,
	page=0,
	page_size=30,
	force_no_paging=False,
)

# Resolve fiscal period from year automatically.
posts_2025 = wrapper.partner_ledger.get_posts_for_year(
	2247873100,
	2025,
	context_type="ContextType_Customer",
	post_type="PartnerPostType_CustomerPayment",
)

# Convenience facades are also available on wrapper.
same_posts = wrapper.get_partner_posts(2247873100, context_type="ContextType_Customer")
customer_posts = wrapper.get_customer_partner_posts(2247873100)
supplier_posts = wrapper.get_supplier_partner_posts(2247873100)
```

Alias examples for `post_type`: `invoice`, `credit_note`, `payment`, `supplier_invoice`,
`supplier_credit_note`, `supplier_payment`.

Note: the current generated client does not expose a direct `fiscal_period_id` argument for this endpoint;
use `fiscal_date_from`/`fiscal_date_to` or `get_posts_for_year(...)`.

Strict safe settlement helper:

```python
# Build payload with strict validation before executing settlement.
payload = wrapper.build_partner_settlement_payload_safe(
	2247873100,
	[3020754398, 2900254804],
	pay_date="2025-12-19",
)

# Executes PUT /Order/Pay with validated payload.
result = wrapper.settle_partner_posts_safe(
	2247873100,
	[3020754398, 2900254804],
	pay_date="2025-12-19",
)
```

Safety behavior:
- Uses unsettled-partner-post lookup before settlement.
- Requires all selected post ids to be present in unsettled list.
- Requires selected post `RemainingAmount` sum to be exactly `0`.
- Auto-fetches currency-difference tag from `LedgerTag/CurrencyDifferenceTag`.
- Enforces strict rule: every `ledgerPosts[].Amount` is `0`.

Full settlement logic (implemented):
1. Resolve target partner id (for example by account number via `wrapper.get_partner_by_account_number(...)`).
2. Read open posts with `wrapper.get_partner_unsettled_posts(...)`.
3. Pick candidate post ids to settle (typically one invoice and one payment with opposite `RemainingAmount`).
4. Build safe payload with `wrapper.build_partner_settlement_payload_safe(...)`.
5. Inside payload builder, wrapper validates:
6. `partner_post_ids` is non-empty and has no duplicates.
7. Every id exists in current unsettled posts for the partner.
8. All selected posts share one `CurrencyAbbreviation`.
9. Sum of selected `RemainingAmount` (fallback `Amount`) equals `0` exactly (Decimal math).
10. Currency-difference ledger tag is fetched automatically from `LedgerTag/CurrencyDifferenceTag`.
11. `ledgerPosts` is constructed with strict zero-amount adjustment (`Amount = 0`).
12. `payDate` is converted to Xena fiscal-day int.
13. `partialSettleId` defaults to the first selected post id unless explicitly provided.
14. Execute settlement with `wrapper.settle_partner_posts_safe(...)`, which sends validated payload to `PUT /Order/Pay`.

Search unsettled posts globally by invoice number (no `partner_id` required upfront), via
`GET Payment/UnsettledPost`:

```python
# query_string is matched against post fields such as VoucherNumber.
result = wrapper.search_unsettled_posts("111815")

for entity in result["Entities"]:
	print(entity["PartnerId"], entity["VoucherNumbers"], entity["Amount"])

# include_manual_payment defaults to True; per_date accepts FiscalDateDays int, date, or ISO string.
result = wrapper.search_unsettled_posts(
	"111815",
	include_manual_payment=False,
	per_date="2025-12-31",
)
```

`per_date` is normalized to Xena's `FiscalDateDays` (epoch-day int) the same way as other
date-accepting methods in this wrapper (`to_fiscal_date_int`/`normalize_per_date`). An empty
`query_string` raises `PartnerLedgerError` (a `ValueError` subclass).


Failure behavior:
1. Unknown post ids, mixed currency, non-zero sum, missing currency tag, or non-zero ledger adjustment raise `PartnerLedgerError` before write.
2. API-level validation errors are still returned by Xena if backend state changes between validation and submit.

Recommended usage pattern:
1. Use newest selected post date as `pay_date` (often payment date).
2. Preview payload first with `build_partner_settlement_payload_safe(...)`.
3. Submit with `settle_partner_posts_safe(...)` only after review in high-risk automation flows.

Live verified scenario:
1. Partner account: `*AccountNumber*` (`PartnerName`, partner id `2247873100`).
2. Selected unsettled posts: `3020754398` (`-6693.75`) and `2900254804` (`6693.75`).
3. Sum check: `0.00` (passes strict validation).
4. Settlement date: newest selected post date (`payDate=20420`, `2025-11-28`).
5. Built payload included:
6. `ledgerPosts[0].LedgerTagId=2180183781` (`Valutakursdifferanse`)
7. `ledgerPosts[0].Amount=0`
8. `currencyAbbreviation="NOK"`
9. `partnerPostIds=[3020754398, 2900254804]`
10. `partialSettleId=3020754398`
11. Execution result from `settle_partner_posts_safe(...)`: `Success=True`, `StatusCode=200`, `Errors=[]`.

### Register incoming customer payments

`wrapper.partner_ledger.build_customer_payment_payload(...)` prepares a payment
using read calls only. `pay_customer_invoices(...)` validates again and sends one
`PUT /Api/Fiscal/{fiscalId}/Order/Pay` through the generated client.
Existing `settle_partner_posts_safe(...)` remains a zero-sum matching operation.

```python
from decimal import Decimal

payment = dict(
    partner_id=customer_id,
    partner_post_ids=[invoice_partner_post_id],  # not OrderId or invoice number
    amount=Decimal("123.45"),  # positive NOK, not ore
    payment_ledger_tag_id=bank_ledger_tag_id,  # Xena ID, not account number
    pay_date="2026-10-07",
)
payload = wrapper.partner_ledger.build_customer_payment_payload(**payment)
# Explicit write when the application is ready:
# result = wrapper.partner_ledger.pay_customer_invoices(**payment)
```

Initial scope is full payment of open NOK customer invoices in a NOK accounting
setup, without currency conversion. Selected posts must belong to the supplied
customer, and their positive RemainingAmount total must match the payment exactly.
The selected account must be returned by SettlementTag. Validation failures raise
PartnerLedgerError before writing. Closed invoices, underpayments and overpayments
remain the application's responsibility; there is no automatic journal fallback.

The payload follows the historical PHP PayCustomerInvoice helper: camelCase outer
keys, PascalCase ledger rows, all settlement and currency-difference accounts,
with the amount on the selected bank account and zero on the other rows.
PartialSettleId is omitted as in that helper. PayDate uses fiscal epoch days.
The payment flows have mocked regression tests and have been exercised with
controlled live invoice, reskontro and bank-ledger readback. Applications must still
verify each result and retain a durable claim before any financial write.

Client responses are returned unchanged and API exceptions propagate. Inspect any
application-level errors in a successful HTTP response. No automatic retry is made.
After timeout or connection loss, reconcile the outcome before another write.
The caller owns per-payment idempotency, concurrency control and OCR import state.
Preparing a payload does not reserve the invoice; it may change before submission.
Authentication is inherited from the wrapper; an OAuth-only OCR policy belongs to
the calling application. No client-package changes are needed.


### Customer receipts, credit and mixed cash payments

Version 1.7 adds these task-oriented helpers without changing the positive-only
`pay_customer_invoices` contract:

- `partner_ledger.resolve_customer_invoice_post_id`: resolve the actual customer
  ledger post, not an order or invoice-entity ID. Validates ownership, voucher,
  original/open amount, currency and date.
- `build_customer_cash_settlement_payload` / `pay_customer_cash_settlement`:
  exact positive receipts or negative customer-credit-note refunds.
- `build_customer_split_cash_payload` / `pay_customer_split_cash`: one exact full
  settlement across several settlement accounts in a **single** Order/Pay request.
  Pass `allocations=[{"payment_ledger_tag_id": card_tag_id, "amount": "80.00"},
  {"payment_ledger_tag_id": cash_tag_id, "amount": "20.00"}]` and `pay_date`.
  Accounts must be active settlement tags, signs must agree, and the sum must
  equal the selected invoice's current remaining amount. No rounding or retries.
- `customer_receipt.build_plan`: read-only allocation of a bank receipt between
  invoice principal, unallocated customer credit and explicitly supplied income
  allocations. Supports partial payments, exact cents, expected balance checks,
  bank-account validation and income accounts without default VAT.
- `customer_receipt.create_draft(plan, ledger_id=...)`: revalidates the plan and
  creates voucher draft lines in an explicitly selected ledger. It does not
  bookkeep or distribute documents. The caller must retain returned line IDs and
  handle uncertain or partial outcomes before retrying.
- `voucher_draft.preview_convenience_rows`: resolve draft DTOs with reads only.
- `partner.update_customer_invoice_email`: update `InvoiceEmail` on the existing
  customer context, preserving the context's version. A blank value clears it.
- `order_write.update_line`: update an existing order line; rejects invoiced lines.

The caller owns receipt identity, duplicate detection, concurrent claims, approval
and reconciliation. A preview does not reserve the invoice balance or determine
whether a surplus is interest, a fee or credit. No helper retries financial writes
or infers income from an unexplained excess payment.

### Bank update error handling (1.8.1)

Bank update HTTP status is checked before reading the response body. A 4xx/5xx
response raises `requests.HTTPError` with its response/status available, even if
the server sends a truncated chunked error body. Failed responses are closed
without consuming their bodies. This improves diagnostics; it does not resolve
server-side failures or mean the bank update did not execute.

Empty successful responses still return `None`. A truncated successful response
still raises a transport error, never an empty success. Updates are not retried.


### Batch-scoped draft fiscal-year validation (1.8.2)

```python
with wrapper.voucher_draft.batch(ledger_id, [row["date"] for row in rows]):
    for dto in prepared_dtos:
        wrapper.voucher_draft.create_line(dto)
```

The context resolves all supplied dates before the first write, rejects mixed fiscal
periods, checks existing draft lines and sets/verifies the ledger period once.
Create and update calls inside it validate their ledger and posting date against
that period locally, including dates not supplied initially. Fiscal period bounds
are inclusive and may differ from calendar years. Each new batch reads fresh data;
normal single calls keep their existing live checks. Exceptions always clear the
batch state. No fiscal year is created automatically.

Use one workflow per execution, under the caller's ledger lock. Nested/concurrent
contexts on the same workflow are rejected. Do not change the shared ledger's year
in Xena while a batch is running; this context cannot lock Xena's UI. The caller
retains responsibility for duplicate protection and verifying created draft lines.
