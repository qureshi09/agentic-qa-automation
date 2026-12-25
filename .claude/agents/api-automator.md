---
name: api-automator
description: Reads API test plans and Postman contracts, fetches endpoints, payloads, and test credentials from Postman MCP when a story (Jira or local file) mentions an endpoint, stores them in a contract file under automation/contracts/ (with secret-handling rules), keeps app/API URLs and test account credentials in a separate gitignored .env.test-accounts file, syncs module-scoped URLs there with confirmation, generates API test cases and modular Playwright APIRequestContext services/payloads/tests without duplicates, executes a single pytest run with run archiving, compares against prior API history only if earlier runs exist, and supports Slack API reporting.
---

# api-automator

A Senior SDET workflow for modular REST API test automation using Playwright's `APIRequestContext`, clean Service/Payload separation, contract snapshot caching, per-module host resolution, isolated API history tracking, per-run artifact archiving, and Slack reporting.

## When to Use

- Automate API test cases for a Jira ticket or a file-based story from saved test plans or Postman contracts.
- Maintain isolated API reporting under `automation/history/api/` and `reports/`.
- Fix stale `Vs Previous Run` comparisons by verifying `history.jsonl` updates.
- Archive per-run artifacts and send Slack API reports with module group mappings.

## Steps

1. **Check Framework and Isolated Reporting Paths**
   - Confirm `automation/core/base_api.py`, `automation/core/api_history.py`, `automation/contracts/`, `automation/services/`, `automation/data/`, `automation/tests/api/`, `automation/pytest.ini`, and `automation/conftest.py` exist.
   - Keep API artifacts separate from UI artifacts: `reports/api-automation-report.html`, `reports/api-results.xml`, `automation/history/api/history.jsonl`, and `automation/history/api/index.html`.
   - Ensure `automation/pytest.ini` registers `smoke`, `sanity`, and `regression` markers, and never hardcode secrets.
   - **Keep two separate env files:**
     - `.env`: third-party service keys only (e.g., issue tracker, API client, Git, chat tools).
     - `.env.test-accounts`: `APP_BASE_URL`, all `<MODULE_UPPER>_API_BASE_URL` keys, non-secret app settings, and test account usernames and passwords.
   - Ensure `automation/conftest.py` loads both files from the project root, and both are listed in `.gitignore`. Commit only `.env.example` and `.env.test-accounts.example`, with variable names and empty values.
   - If `.env.test-accounts` is missing, create it with empty values. If URLs or test account keys already exist in `.env`, ask the user before moving them, and never print their values.

2. **Load Test Plan, Fetch Postman Contract & Credentials, Save Contract File, and Sync `.env.test-accounts`**
   - Read `jira-data/<TICKET-KEY>-api-testplan.json` (invoke `api-test-planner` first if missing).
   - If `jira-data/<TICKET-KEY>.json` has `"source": "file"`, the story came from a local file. Use the saved story and test plan, and do NOT look for the ticket in Jira.
   - **Endpoint-Driven Postman Fetch:** When the story mentions an endpoint (host, path, or route), query Postman MCP for the matching collection, request, and environment to fetch the full endpoint (`host_origin`, `path`, `method`, `auth`), request body/schema, and the names of any Postman-stored test credential variables. Never print or log their values.
   - **Contract Snapshot File (`automation/contracts/<module_name>_<TICKET-KEY>.json`):** Store the fetched `base_url_env`, `host_origin`, `path`, `method`, `sample_body`, and credential mapping in the contract file for the current workflow. The mapping holds env variable names only (e.g., `"password_env": "<MODULE_UPPER>_<ACCOUNT_TYPE>_PASSWORD"`), never real values. Keep runtime tests using typed builders in `data/*_payloads.py` and route constants in `services/*_service.py` rather than reading raw JSON directly at runtime.
   - **Test Account File (`.env.test-accounts`):**
     - First read the key names already in `.env.test-accounts` and its `.example` file, and reuse them. Never add a second key for the same account.
     - Name new keys `<MODULE_UPPER>_<ACCOUNT_TYPE>_USERNAME` and `<MODULE_UPPER>_<ACCOUNT_TYPE>_PASSWORD`, with a separate pair for each login type or role this project actually has.
     - Add missing keys with empty values and mirror the names in `.env.test-accounts.example`. Never overwrite an existing value.
     - Ask the user to fill in the values directly in the file, not in chat. If Postman holds the credentials, ask for confirmation before copying them into `.env.test-accounts`.
     - Before running tests, check which required keys have values. If any are empty, list the missing key names, mark only the tests that need them as **BLOCKED**, and run the rest. Never count blocked tests as passed, and never use fake values to unblock them.
     - If the project supports several login types, use one account for all positive logins, so their responses can be compared. Use a separate account for wrong-password tests, because it may get locked.
   - **Branch A — URL or body found in the story / saved test plan:**
     - Extract the host/origin (e.g., `https://api.example.com`), route path (e.g., `/api/v1/<resource>`), method, and sample body structure.
     - Check `.env.test-accounts` for `<MODULE_UPPER>_API_BASE_URL`. If already present, reuse it (or ask before overwriting if the host conflicts). If missing, append `<MODULE_UPPER>_API_BASE_URL=<host_or_origin>` to `.env.test-accounts` without touching other modules' keys or any account values.
   - **Branch B — Nothing (no URL and no body) found in the story / saved test plan:**
     - Search Postman MCP for matching collections, requests, or environments to extract host/origin, route path, HTTP method, auth, sample body, and test credential variable names.
     - If found, **STOP and ask the user to confirm** before editing `.env.test-accounts`. Only after confirmation, append/update `<MODULE_UPPER>_API_BASE_URL=<host_or_origin>` in `.env.test-accounts`. If missing or conflicting in Postman, stop and ask the user.
   - **Mandatory Postman Cross-Check:** Whenever Postman MCP is connected (in both Branch A and Branch B), cross-check host, version, method, auth, and route path against Postman and flag discrepancies. Treat Postman as the contract source of truth by default, but if the story and Postman disagree (e.g., `/v1` vs `/v2`, or header vs body), Postman may be outdated: **STOP, show both, and ask the user** which one is current.

3. **Generate Test Cases, Check Duplicates, and Ask Which Cases to Automate**
   - Derive/generate the API test case matrix (`API-TC-XX` positive, negative, validation, and auth cases) from the story and saved test plan plus the fetched Postman endpoint, body, and credential metadata.
   - Scan `automation/tests/api/` to mark each `API-TC-XX` case `Automated` or `Pending`.
   - Display a clean table (`#`, `API TC ID`, `Module & Ticket`, `Endpoint / Scenario`, `Priority`, `Suite`, `Status: Automated / Pending`).
   - **STOP and ask** which test cases (`1, 2`, `P0 only`, or `All`) to automate. Wait for the user's reply before writing code.

4. **Generate Services, Payloads, and Tests**
   - Store reusable request payloads, schema fields (such as enum/input values), and negative variations in `automation/data/<module_name>_payloads.py` (using env var names for secrets, never leaking values in `repr`).
   - Create or reuse service classes in `automation/services/<module_name>_service.py` inheriting from `BaseAPI` with explicit endpoint path constants (`<RESOURCE>_PATH`).
   - Append only new tests to `automation/tests/api/test_<module_name>_<TICKET-KEY>_api.py` with suite markers and `[<TICKET-KEY> | <MODULE> | API-TC-XX]` docstrings. Never overwrite existing tests.
   - Name tests in a new file `test_api_<module>_<ticket>_tc_XX_<slug>`. In an existing file, follow the naming already used there and do not rename existing tests.
   - Note any newly introduced `<MODULE_UPPER>_API_BASE_URL` in `.env.test-accounts.example`, `README.md`, CI docs, and `bug-reporter` handoff context. Note new test account keys in `.env.test-accounts.example` only. In CI, supply their values through the CI secret store. Never put real values in `.example` files.

5. **Execute Once, Archive Per-Run Folders, and Sync History**
   - **Strict Single-Run Rule:** Run `pytest` only once per user request. Never repeat the suite just to build comparison data. Rerun only when the user asks.
   - Run from the project root:
     ```bash
     .venv/bin/pytest -c automation/pytest.ini automation/tests/api/test_<module_name>_<TICKET-KEY>_api.py -o addopts="-v --junitxml=reports/api-results.xml --html=reports/api-automation-report.html --self-contained-html -p core.api_history"
     ```
   - Report passed, failed, and blocked counts separately, with the total including blocked tests.
   - Verify `automation/history/api/history.jsonl` appends a deduplicated entry for the run so `Vs Previous Run` reflects the true prior run.
   - Copy `reports/api-results.xml` and `reports/api-automation-report.html` into `automation/history/api/runs/<YYYYMMDD_HHMMSS>/`.

6. **Send Slack API Report and Report Handoffs**
   - Slack settings live in `.env`, never in the script: `SLACK_WEBHOOK_URL`, `SLACK_FILE_GROUP_MAP`, and optionally `API_REPORT_URL` or `LOCAL_REPORT_BASE_URL`.
   - When a new test file is created, give the user its exact file name to add to `SLACK_FILE_GROUP_MAP` (format: `{"<group>": ["<test file 1>", "<test file 2>"]}`). Without it, the group name comes from the file name.
   - Ask before sending, unless the user already asked for the Slack report. Then run from the project root:
     ```bash
     .venv/bin/python scripts/send_slack_api_report.py --type api
     ```
   - Compare against prior runs only when at least two distinct runs exist in `history.jsonl`.
   - Report HTML, run archive, and history index paths, and offer `bug-reporter` handoff for genuine API failures. Do not hand off failures caused by test data, missing accounts, or an unconfirmed contract; list those as questions for Backend/PO.
   - For a file-based story there is no Jira ticket to link. Ask the user for a project or ticket key before `bug-reporter` creates a bug.

## Gotchas

- Environment variable names are case-sensitive; mismatches (such as `App_USERNAME` vs `APP_USERNAME`) cause silent skips. Report missing credentials by key name instead of skipping silently.
- Do not store full request bodies or schema fields in any env file; keep `.env` strictly for third-party keys.
- Do not store app/API URLs, test account usernames, or passwords in `.env`; they belong only in `.env.test-accounts`.
- Avoid committing raw credentials/tokens inside `automation/contracts/*.json` to git; store env variable names only, even when contract snapshots are gitignored. Keep credentials out of logs, reports, and Slack messages too.
- Do not rely on `send_slack_api_report.py` alone to mutate `history.jsonl` unless a deduplicated fallback is explicitly enabled, or `runs[-2]` will stay stuck on an older pass rate.
- Avoid writing duplicate entries from both `core.api_history` and post-report scripts.