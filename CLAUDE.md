## Step 2: Run Everything in Claude Code with One Short Command

### Option A: Run Full Web UI QA Pipeline
```text
Run full UI QA for QP-4
```
1. `qa-reviewer` — Evaluates the Jira user story and generates `reports/<TICKET-KEY>-review.html`.
2. `test-planner` — Generates the Web UI `.docx` Test Plan (`reports/<TICKET-KEY>-test-plan.docx`).
3. `playwright-planner` — Scaffolds `automation/`, lists test cases, and asks which cases, execution mode (Simple/Parallel), and browser(s) to run.
4. `playwright-generator` — Generates non-duplicate POM and pytest scripts for the selected cases.
5. `playwright-healer` — Executes the suite on the chosen browser(s), self-heals broken locators/waits, and hands off genuine failures to `bug-reporter`.
6. `qa-status-reporter` — Asks whether to generate a Daily QA Status Report (`1`) or Final QA Sign-Off Report (`2`).
7. `git-manager` — Commits, resolves any conflicts, and pushes changes safely to Git.

---

### Option B: Run Full REST API QA Pipeline
```text
Run full API QA for QP-4
```
1. `api-reviewer` — Evaluates API specs against Jira & Postman MCP and generates `reports/<TICKET-KEY>-api-review.html`.
2. `api-test-planner` — Generates the REST API `.docx` Test Plan (`reports/<TICKET-KEY>-api-test-plan.docx`).
3. `api-automator` — Asks which API cases to automate, generates Service/Payload/pytest scripts, executes once, and hands off genuine failures to `bug-reporter`.
4. `qa-status-reporter` — Asks whether to generate a Daily QA Status Report (`1`) or Final QA Sign-Off Report (`2`).
5. `git-manager` — Commits, resolves any conflicts, and pushes changes safely to Git.
