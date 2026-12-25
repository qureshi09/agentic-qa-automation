# AI QA Automation Framework (Web UI + REST API + Figma Design Audit)

An end-to-end **Agentic QA Automation Framework** powered by **Claude Code Subagents**, **Playwright** (Web UI & `APIRequestContext`), **Pytest**, **Jira REST API**, **Postman MCP**, **Figma MCP**, and **Python Policy Gates** (`bug_gate.py` & `git_gate.py`).

It reviews Jira user stories, Figma-to-live UI audits, generates `.docx` UI & API test plans, audits Figma designs against live pages, scaffolds Page Object Model (POM) and API Service code dynamically, self-heals flaky locators, logs Jira bugs with screenshots, generates HTML status/sign-off reports, and safely manages Git pushes.

---

## Step 1: Environment & Dependencies Setup

1. **Clone the repository**

   ```bash
   git clone https://github.com/qureshi09/agentic-qa-automation.git
   cd agentic-qa-automation
   ```

2. **Create the env files in the project root**

   ```bash
   cp .env.example .env
   cp .env.test-accounts.example .env.test-accounts
   ```

   **`.env`**: third-party keys only

   ```env
   JIRA_BASE_URL=https://your-company.atlassian.net
   JIRA_EMAIL=your-email@example.com
   JIRA_API_TOKEN=your_jira_api_token
   POSTMAN_API_TOKEN=your_postman_api_token
   SLACK_WEBHOOK_URL=your_slack_webhook_url
   SLACK_FILE_GROUP_MAP={"authentication":["",""]}
   GITHUB_USERNAME=your-github-username
   GITHUB_EMAIL=your-email@example.com
   GITHUB_REPO_URL=https://github.com/your-github-username/your-repo.git
   ```

   **`.env.test-accounts`**: app/API URLs and test accounts, shared by UI and API tests

   ```env
   # UI only
   WEBSITE_URL=https://example.com

   # Shared: UI + API
   APP_BASE_URL=https://example.com
   LOGIN_API_BASE_URL=https://example.com
   API_PLATFORM=web

   # Main account for valid logins
   LOGIN_EMAIL_USERNAME=
   LOGIN_EMAIL_PASSWORD=

   # Separate account for wrong-password tests (it may get locked)
   LOGIN_NEGATIVE_USERNAME=
   LOGIN_NEGATIVE_PASSWORD=
   ```

   See `.env.test-accounts.example` for the full list of keys. Tests that need an empty account are skipped and reported as blocked.

   > Never commit `.env` or `.env.test-accounts`. Commit only the `.example` files, without real values.

3. **Create a Python virtual environment & install dependencies**

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install pytest pytest-playwright pytest-html pytest-xdist python-dotenv python-docx
   playwright install
   ```

4. **Verify CLI utilities & policy gates**

   ```bash
   .venv/bin/python fetch_jira.py --help
   .venv/bin/python scripts/git_gate.py --allow-direct-main
   ```

5. **Configure MCP Servers (Playwright, Postman & Figma)**
   - **Add Playwright MCP** *(for live browser auto-exploration, UI audit & self-healing)*:
     ```bash
     claude mcp add playwright -- npx @playwright/mcp@latest
     ```
   - **Add Postman MCP** *(for REST API endpoint & schema discovery)*:
     ```bash
     set -a && source .env && set +a
     claude mcp add --transport http postman https://mcp.postman.com/mcp --header "Authorization: Bearer $POSTMAN_API_TOKEN"
     ```
   - **Add Figma MCP** *(for Figma-to-Live UI comparison — choose either option)*:
     - **Option 1 — Official Claude Code Plugin (Recommended):** Run inside Claude Code:
       ```text
       /plugin install figma@claude-plugins-official
       ```
     - **Option 2 — Remote HTTP MCP Server:**
       ```bash
       claude mcp add --transport http figma https://figma.com
       ```
     *(After adding, run `/mcp` inside Claude Code and complete the browser OAuth sign-in once.)*
   - **Verify all MCP servers are connected:**
     ```bash
     claude mcp list
     ```

---

## Reset / Clean Reinstall (If Setup Breaks)

If your virtual environment, MCP cache, or generated artifacts get corrupted and you want a clean slate:

```bash
rm -rf .venv .venv* .playwright-mcp automation reports jira-data logs __pycache__ .pytest_cache
```

After cleaning, re-run **Steps 3–5** above to recreate `.venv`, reinstall dependencies, and verify MCP servers.

---

## Step 2: Run Everything in Claude Code with One Short Command

Open Claude Code in this project directory and run any workflow below:

### Option A: Run Full Web UI QA Pipeline (Includes Figma Audit)
```text
Run full UI QA for QP-5
```

### Option B: Run Full REST API QA Pipeline
```text
Run full API QA for QP-5
```

Or use a local story file instead of a Jira ticket:

```text
Run full API QA for stories/api/signup-story.txt
```

### Option C: Run Standalone Figma vs. Live UI Design Audit
```text
Run figma-ui-auditor for QP-4. Fetch the Figma design from Jira, compare it with the live website, list all issues, and ask me which ones to report in Jira. Do NOT run the full QA pipeline.

OR

Use figma-ui-auditor: Compare this attached design screenshot with <website url> for <module name> and list down any UI discrepancies.
```

### Send Slack notifications:
```bash
.venv/bin/python scripts/send_slack_report.py
```

---

## Demo Video

▶️ **[Watch Full End-to-End Web UI QA Walkthrough (Google Drive)](https://drive.google.com/file/d/1zY5HKxXSMvNfNrFiFKAZgQrqHtTcp-pF/view?usp=sharing)**

> Demonstrates running `Run full UI QA for QP-5` from Jira intake and test plan generation to live Playwright MCP exploration, self-healing execution, and policy-gated Git push.

---

## Repository Structure

```text
├── .claude/agents/       # 12 specialized UI, API, Figma Audit, Bug, Status & Git subagents
├── scripts/
│   ├── bug_gate.py       # Blocks unmasked secrets, missing screenshots & duplicate bugs
│   └── git_gate.py       # Blocks direct main pushes, leaked secrets, raw locators & sleeps
├── fetch_jira.py         # Jira REST API v3 client, Figma/attachment extractor & .docx/.html builder
├── CLAUDE.md             # One-command UI, API & Figma audit pipeline shortcuts
├── .gitignore
└── README.md
```

> **Note:** `automation/`, `reports/`, and `jira-data/` are gitignored and generated dynamically when you run the pipeline on a ticket.
