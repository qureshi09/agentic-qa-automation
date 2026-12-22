import os
import re
import sys
import json
import base64
import urllib.request


def load_env(path=".env"):
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ[k.strip()] = v.strip().strip('"').strip("'")


def extract_text(node):
    if not node:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, dict):
        if node.get("type") == "inlineCard":
            return node.get("attrs", {}).get("url", "")
        if node.get("type") == "text":
            text = node.get("text", "")
            for mark in node.get("marks", []):
                if mark.get("type") == "link" and mark.get("attrs", {}).get("href"):
                    href = mark["attrs"]["href"]
                    return href if text == href else f"{text} ({href})"
            return text
        parts = [extract_text(child) for child in node.get("content", [])]
        sep = "\n" if node.get("type") in ("paragraph", "bulletList", "orderedList", "listItem", "heading") else ""
        return sep.join(p for p in parts if p)
    if isinstance(node, list):
        return "\n".join(extract_text(item) for item in node if item)
    return ""


def fetch_ticket(ticket):
    load_env()
    base_url = os.environ["JIRA_BASE_URL"].rstrip("/")
    auth = base64.b64encode(f"{os.environ['JIRA_EMAIL']}:{os.environ['JIRA_API_TOKEN']}".encode()).decode()

    req = urllib.request.Request(
        f"{base_url}/rest/api/3/issue/{ticket}",
        headers={"Authorization": f"Basic {auth}", "Accept": "application/json"}
    )
    with urllib.request.urlopen(req) as resp:
        raw = json.loads(resp.read().decode())

    fields = raw.get("fields", {})
    comments = [
        {
            "author": c.get("author", {}).get("displayName", "Unknown"),
            "body": extract_text(c.get("body"))
        }
        for c in fields.get("comment", {}).get("comments", [])
    ]

    raw_blob = json.dumps(raw)
    figma_links = sorted(set(re.findall(r"https://(?:www\.)?figma\.com/(?:file|design|proto)/[^\s\"'\\)]+", raw_blob)))

    ticket_key = raw.get("key") or ticket
    att_dir = f"jira-data/{ticket_key}-attachments"
    downloaded_attachments = []
    for att in fields.get("attachment", []):
        mime = att.get("mimeType", "")
        if mime.startswith("image/"):
            os.makedirs(att_dir, exist_ok=True)
            att_url = att.get("content")
            att_path = f"{att_dir}/{att.get('filename')}"
            att_req = urllib.request.Request(att_url, headers={"Authorization": f"Basic {auth}"})
            with urllib.request.urlopen(att_req) as r, open(att_path, "wb") as out:
                out.write(r.read())
            downloaded_attachments.append(att_path)

    clean_data = {
        "key": ticket_key,
        "project": fields.get("project", {}).get("name"),
        "issue_type": fields.get("issuetype", {}).get("name"),
        "status": fields.get("status", {}).get("name"),
        "priority": fields.get("priority", {}).get("name"),
        "summary": fields.get("summary"),
        "description": extract_text(fields.get("description")),
        "labels": fields.get("labels", []),
        "figma_links": figma_links,
        "attachments": downloaded_attachments,
        "comments": comments
    }

    os.makedirs("jira-data", exist_ok=True)
    out_path = f"jira-data/{clean_data['key']}.json"
    with open(out_path, "w") as f:
        json.dump(clean_data, f, indent=2)
    print(f"Saved clean ticket to {out_path} (Figma links: {len(figma_links)}, Images: {len(downloaded_attachments)})")


def build_docx(json_path, output_path=None):
    from docx import Document
    from docx.shared import Pt, RGBColor
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    def set_cell_bg(cell, hex_color):
        shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>')
        cell._tc.get_or_add_tcPr().append(shading)

    def add_styled_table(doc, headers, rows):
        table = doc.add_table(rows=1, cols=len(headers))
        table.style = "Table Grid"
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        hdr_cells = table.rows[0].cells
        for i, header in enumerate(headers):
            hdr_cells[i].text = header
            set_cell_bg(hdr_cells[i], "1F4E79")
            for p in hdr_cells[i].paragraphs:
                for r in p.runs:
                    r.bold = True
                    r.font.color.rgb = RGBColor(255, 255, 255)
                    r.font.size = Pt(9.5)
        for row_data in rows:
            row_cells = table.add_row().cells
            for i, val in enumerate(row_data):
                row_cells[i].text = str(val)
                for p in row_cells[i].paragraphs:
                    for r in p.runs:
                        r.font.size = Pt(9)
        doc.add_paragraph("")

    with open(json_path) as f:
        data = json.load(f)

    doc = Document()
    doc.add_heading(f"Test Plan: {data['ticket_key']} - {data['summary']}", level=0)

    doc.add_heading("1. Purpose", level=1)
    doc.add_paragraph(data.get("purpose", ""))
    doc.add_heading("Review History", level=2)
    add_styled_table(doc, ["Date", "Reviewers", "Status"], data.get("review_history", [["TBD", "TBD", "Draft"]]))
    doc.add_heading("Acronyms", level=2)
    for item in data.get("acronyms", []):
        doc.add_paragraph(item, style="List Bullet")

    doc.add_heading("2. Test Plan Scope", level=1)
    doc.add_heading("2.1 In Scope", level=2)
    for item in data.get("in_scope", []):
        doc.add_paragraph(item, style="List Bullet")
    doc.add_heading("2.2 Out of Scope", level=2)
    for item in data.get("out_of_scope", []):
        doc.add_paragraph(item, style="List Bullet")

    doc.add_heading("3. Testing Timelines", level=1)
    add_styled_table(
        doc,
        ["Project Milestone", "Start Date", "End Date", "Status"],
        data.get("timelines", [["QA Environment Setup", "TBD", "TBD", "Upcoming"]])
    )

    doc.add_heading("4. Entry & Exit Criteria", level=1)
    doc.add_heading("4.1 Entry Criteria", level=2)
    for item in data.get("entry_criteria", []):
        doc.add_paragraph(item, style="List Bullet")
    doc.add_heading("4.2 Exit Criteria", level=2)
    for item in data.get("exit_criteria", []):
        doc.add_paragraph(item, style="List Bullet")

    doc.add_heading("5. Test Environment & Setup", level=1)
    doc.add_heading("5.1 Target Devices / Platforms", level=2)
    add_styled_table(doc, ["Tier", "Device / Platform", "OS / Model", "Locale"], data.get("devices", [["TBD", "TBD", "TBD", "TBD"]]))
    doc.add_heading("5.2 Builds & Weblabs / Feature Flags", level=2)
    for item in data.get("builds_weblabs", []):
        doc.add_paragraph(item, style="List Bullet")
    doc.add_heading("5.3 Test Data & Accounts", level=2)
    for item in data.get("test_data", []):
        doc.add_paragraph(item, style="List Bullet")

    doc.add_heading("6. Test Scenarios", level=1)
    for group in data.get("scenario_groups", []):
        doc.add_heading(group.get("group_name", "Scenarios"), level=2)
        cases = group.get("cases", [])
        has_suite = any(len(c) >= 7 for c in cases)
        headers = (
            ["#", "Requirement", "Scenario", "Test Steps", "Expected Verification", "Priority", "Suite"]
            if has_suite
            else ["#", "Requirement", "Scenario", "Test Steps", "Expected Verification", "Priority"]
        )
        rows = [list(c[:6]) + ([c[6]] if has_suite else []) for c in cases]
        add_styled_table(doc, headers, rows)

    doc.add_heading("7. Overlay / Latency & Fallback Testing", level=1)
    for item in data.get("latency_fallback", []):
        doc.add_paragraph(item, style="List Bullet")

    doc.add_heading("8. Test Case Management & Bug Reporting", level=1)
    for item in data.get("bug_reporting", []):
        doc.add_paragraph(item, style="List Bullet")

    doc.add_heading("9. Resources, POCs & Open Questions", level=1)
    doc.add_heading("9.1 POCs", level=2)
    add_styled_table(doc, ["Team", "Resource", "Role"], data.get("pocs", [["QA", "TBD", "QAE"]]))
    doc.add_heading("9.2 Open Questions", level=2)
    for i, q in enumerate(data.get("open_questions", []), 1):
        doc.add_paragraph(f"{i}. {q}")

    os.makedirs("reports", exist_ok=True)
    out_file = output_path or f"reports/{data['ticket_key']}-test-plan.docx"
    doc.save(out_file)
    print(f"Saved Test Plan DOCX to {out_file}")


def create_bug(bug_json_path):
    load_env()
    base_url = os.environ["JIRA_BASE_URL"].rstrip("/")
    auth = base64.b64encode(f"{os.environ['JIRA_EMAIL']}:{os.environ['JIRA_API_TOKEN']}".encode()).decode()

    with open(bug_json_path) as f:
        data = json.load(f)

    project_key = data["parent_story"].split("-")[0]

    def para(text, bold_prefix=None):
        content = []
        if bold_prefix:
            content.append({"type": "text", "text": bold_prefix, "marks": [{"type": "strong"}]})
        if text:
            content.append({"type": "text", "text": text})
        return {"type": "paragraph", "content": content}

    adf_blocks = [
        para(data.get("environment", "Web / Staging"), "Environment / URL: "),
        para(data.get("test_account", "Configured in .env (credentials masked)"), "Test account: "),
        para(data.get("prerequisite", "User logged in and feature accessible"), "Prerequisite: "),
        para("", "Repro steps:"),
        {
            "type": "orderedList",
            "content": [
                {"type": "listItem", "content": [para(step)]}
                for step in data.get("repro_steps", [])
            ]
        },
        para(data.get("expected_result", ""), "Expected results: "),
        para(data.get("actual_result", ""), "Actual result: "),
        para(data.get("repro_rate", "1/1 (Automated Pytest Run)"), "Repro Rate: "),
        para(data.get("testcase_impacted", ""), "Testcase Impacted: "),
        para(data.get("error_logs", ""), "Execution Logs / Trace: "),
        para(os.path.basename(data["screenshot_path"]) if data.get("screenshot_path") else "None", "Attached screenshot for reference: "),
    ]

    payload = {
        "fields": {
            "project": {"key": project_key},
            "summary": data["summary"],
            "issuetype": {"name": "Bug"},
            "description": {"type": "doc", "version": 1, "content": adf_blocks},
            "labels": data.get("labels", ["qa-automation", "playwright"])
        }
    }

    req = urllib.request.Request(
        f"{base_url}/rest/api/3/issue",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Basic {auth}",
            "Accept": "application/json",
            "Content-Type": "application/json"
        },
        method="POST"
    )
    with urllib.request.urlopen(req) as resp:
        created = json.loads(resp.read().decode())
    bug_key = created["key"]
    print(f"Created Jira Bug: {bug_key}")

    link_payload = {
        "type": {"name": "Relates"},
        "inwardIssue": {"key": bug_key},
        "outwardIssue": {"key": data["parent_story"]}
    }
    req = urllib.request.Request(
        f"{base_url}/rest/api/3/issueLink",
        data=json.dumps(link_payload).encode("utf-8"),
        headers={
            "Authorization": f"Basic {auth}",
            "Accept": "application/json",
            "Content-Type": "application/json"
        },
        method="POST"
    )
    with urllib.request.urlopen(req):
        pass
    print(f"Linked {bug_key} to {data['parent_story']}")

    shot = data.get("screenshot_path")
    if shot and os.path.exists(shot):
        boundary = "----QABugBoundary" + base64.b64encode(os.urandom(8)).decode()
        with open(shot, "rb") as f:
            file_bytes = f.read()
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{os.path.basename(shot)}"\r\n'
            "Content-Type: image/png\r\n\r\n"
        ).encode() + file_bytes + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            f"{base_url}/rest/api/3/issue/{bug_key}/attachments",
            data=body,
            headers={
                "Authorization": f"Basic {auth}",
                "Accept": "application/json",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "X-Atlassian-Token": "no-check"
            },
            method="POST"
        )
        with urllib.request.urlopen(req):
            pass
        print(f"Attached screenshot {os.path.basename(shot)} to {bug_key}")
    else:
        print("No screenshot attached (path missing or not found)")

    print(f"Bug URL: {base_url}/browse/{bug_key}")
    return bug_key


def fetch_status_data(ticket):
    load_env()
    base_url = os.environ["JIRA_BASE_URL"].rstrip("/")
    auth = base64.b64encode(f"{os.environ['JIRA_EMAIL']}:{os.environ['JIRA_API_TOKEN']}".encode()).decode()
    headers = {"Authorization": f"Basic {auth}", "Accept": "application/json"}

    def get(path):
        req = urllib.request.Request(f"{base_url}{path}", headers=headers)
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read().decode())

    raw = get(f"/rest/api/3/issue/{ticket}?fields=summary,status,priority,issuetype,issuelinks,labels")
    fields = raw.get("fields", {})

    bugs = []
    for link in fields.get("issuelinks", []):
        issue = link.get("inwardIssue") or link.get("outwardIssue")
        if not issue:
            continue
        if issue.get("fields", {}).get("issuetype", {}).get("name") != "Bug":
            continue
        b = get(f"/rest/api/3/issue/{issue['key']}?fields=summary,status,priority,assignee,created,resolutiondate,labels")
        bf = b.get("fields", {})
        bugs.append({
            "key": b.get("key"),
            "url": f"{base_url}/browse/{b.get('key')}",
            "summary": bf.get("summary"),
            "status": (bf.get("status") or {}).get("name"),
            "status_category": ((bf.get("status") or {}).get("statusCategory") or {}).get("name"),
            "priority": (bf.get("priority") or {}).get("name"),
            "assignee": (bf.get("assignee") or {}).get("displayName", "Unassigned"),
            "created": bf.get("created"),
            "resolved": bf.get("resolutiondate"),
            "labels": bf.get("labels", []),
        })

    status_data = {
        "key": raw.get("key"),
        "url": f"{base_url}/browse/{raw.get('key')}",
        "summary": fields.get("summary"),
        "status": (fields.get("status") or {}).get("name"),
        "priority": (fields.get("priority") or {}).get("name"),
        "issue_type": (fields.get("issuetype") or {}).get("name"),
        "linked_bugs": bugs,
    }

    os.makedirs("jira-data", exist_ok=True)
    out_path = f"jira-data/{raw.get('key')}-status-raw.json"
    with open(out_path, "w") as f:
        json.dump(status_data, f, indent=2)
    print(f"Saved status data ({len(bugs)} linked bugs) to {out_path}")


USAGE = """Usage:
  python3 fetch_jira.py <TICKET-KEY>                 Fetch ticket into jira-data/<KEY>.json
  python3 fetch_jira.py --docx <testplan.json>       Build reports/<KEY>-test-plan.docx
  python3 fetch_jira.py --api-docx <api-plan.json>   Build reports/<KEY>-api-test-plan.docx
  python3 fetch_jira.py --create-bug <bug.json>      Create Jira Bug, link to parent, attach screenshot
  python3 fetch_jira.py --status-data <TICKET-KEY>   Fetch story + linked bugs into jira-data/<KEY>-status-raw.json"""


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(USAGE)
        sys.exit(0 if args else 1)
    cmd = args[0]
    if cmd == "--api-docx":
        if len(args) < 2:
            print(USAGE)
            sys.exit(1)
        with open(args[1]) as f:
            d = json.load(f)
        build_docx(args[1], output_path=f"reports/{d['ticket_key']}-api-test-plan.docx")
    elif cmd in ("--docx", "--create-bug", "--status-data"):
        if len(args) < 2:
            print(USAGE)
            sys.exit(1)
        {"--docx": build_docx, "--create-bug": create_bug, "--status-data": fetch_status_data}[cmd](args[1])
    else:
        fetch_ticket(cmd)
