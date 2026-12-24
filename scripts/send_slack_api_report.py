import argparse
import ast
import json
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

# Required in .env: SLACK_WEBHOOK_URL
# Optional in .env, so this script stays the same in every project:
#   SLACK_FILE_GROUP_MAP={"<group name>": ["<test file 1>", "<test file 2>"]}
#   SLACK_GROUP_MAP={"<module>": "<group name>"}
# A file that is not listed gets its group from its own name.
FILE_GROUP_MAP: dict[str, str] = {}
DEFAULT_GROUP_MAP: dict[str, str] = {}
GROUP_KEYWORDS: dict[str, list[str]] = {}

# Paths can be overridden in .env, e.g. API_HISTORY_PATH, API_REPORT_PATH, API_JUNIT_PATH, UI_HISTORY_PATH ...
REPORT_TYPES = {
    "ui": {
        "title": "UI Automation Result",
        "history": "automation/history/history.jsonl",
        "report": "reports/automation-report.html",
        "junit": "reports/ui-results.xml",
    },
    "api": {
        "title": "API Automation Result",
        "history": "automation/history/api/history.jsonl",
        "report": "reports/api-automation-report.html",
        "junit": "reports/api-results.xml",
    },
}
ACTIVE = {"type": "api"}


def _normalize_path_key(value: str) -> str:
    cleaned = value.strip().replace("\\", "/").lstrip("./").lower()
    for prefix in ("automation/",):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix):]
    return cleaned


def load_dotenv_if_present(env_path: Path = Path(".env")) -> None:
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and ((val[0] == val[-1] == '"') or (val[0] == val[-1] == "'")):
            val = val[1:-1]
        os.environ.setdefault(key, val)


def load_file_group_map() -> dict[str, str]:
    merged = {_normalize_path_key(k): v.strip().lower() for k, v in FILE_GROUP_MAP.items()}
    raw = os.getenv("SLACK_FILE_GROUP_MAP", "").strip()
    if raw:
        try:
            custom = json.loads(raw)
            if isinstance(custom, dict):
                for k, v in custom.items():
                    if isinstance(v, list):  # {"group": ["file1", "file2"]}
                        for file_name in v:
                            merged[_normalize_path_key(str(file_name))] = str(k).strip().lower()
                    else:  # {"file": "group"}
                        merged[_normalize_path_key(str(k))] = str(v).strip().lower()
        except json.JSONDecodeError:
            print("SLACK_FILE_GROUP_MAP is not valid JSON; ignoring it.", file=sys.stderr)
    return merged


def load_group_map() -> dict[str, str]:
    merged = {k.lower().replace("-", "_"): v for k, v in DEFAULT_GROUP_MAP.items()}
    raw = os.getenv("SLACK_GROUP_MAP", "").strip()
    if raw:
        try:
            custom = json.loads(raw)
            if isinstance(custom, dict):
                for k, v in custom.items():
                    merged[str(k).lower().replace("-", "_")] = str(v)
        except json.JSONDecodeError:
            pass
    return merged


def match_file_group(file_attr: str, file_map: dict[str, str]) -> str | None:
    if not file_attr:
        return None
    norm_full = _normalize_path_key(file_attr)
    if norm_full in file_map:
        return file_map[norm_full]

    for mapped_path, group in file_map.items():
        if norm_full.endswith("/" + mapped_path) or mapped_path.endswith("/" + norm_full):
            return group

    stem = Path(norm_full).stem
    if stem in file_map:
        return file_map[stem]
    return None


def file_from_classname(classname: str) -> str:
    """Rebuild the test file path, because pytest's default JUnit XML has no "file" attribute."""
    parts = classname.split(".")
    for i in range(len(parts) - 1, -1, -1):
        if parts[i].startswith("test_") or parts[i].endswith("_test"):
            return "/".join(parts[: i + 1]) + ".py"
    return ""


def read_group_from_test_file(file_path: str) -> str | None:
    if not file_path:
        return None
    path = Path(file_path)
    if not path.exists():
        return None
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, OSError):
        return None

    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "GROUP":
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        val = node.value.value.strip().lower()
                        if val:
                            return val
    return None


def match_group_keywords(text: str, extra_map: dict[str, str] | None = None) -> str | None:
    if not text:
        return None
    norm = re.sub(r"[-_]+", "_", text.lower())
    compact = norm.replace("_", "")

    if extra_map:
        for key, group in extra_map.items():
            k = re.sub(r"[-_]+", "_", key.lower())
            if re.search(rf"(^|[^a-z0-9]){re.escape(k)}([^a-z0-9]|$)", norm):
                return group

    for group, keywords in GROUP_KEYWORDS.items():
        for kw in keywords:
            k_norm = re.sub(r"[-_]+", "_", kw.lower())
            k_compact = k_norm.replace("_", "")
            if re.search(rf"(^|[^a-z0-9]){re.escape(k_norm)}([^a-z0-9]|$)", norm):
                return group
            if len(k_compact) >= 5 and k_compact in compact:
                return group
    return None


def infer_group_from_name(
    name: str,
    classname: str = "",
    test_name: str = "",
    group_map: dict[str, str] | None = None,
) -> str:
    mapping = group_map if group_map is not None else load_group_map()

    segments = [p.lower().replace("-", "_") for p in Path(name).parts if p]
    segments.extend(seg.lower().replace("-", "_") for seg in classname.split(".") if seg)
    for seg in segments:
        if seg in mapping:
            return mapping[seg]

    # Group by test file, not by test name, so a payment test called
    # "..._login_required" stays in the payment group.
    combined = " ".join(part for part in (name, classname) if part) or test_name
    matched = match_group_keywords(combined, mapping)
    if matched:
        return matched

    cleaned = Path(name).stem.lower().replace("-", "_")
    cleaned = re.sub(r"^(test_|api_)", "", cleaned)
    cleaned = re.sub(r"_(api|[a-z]{2,}_\d+|tc\d+)(_.*)?$", "", cleaned)
    if cleaned in mapping:
        return mapping[cleaned]
    for key, group in mapping.items():
        if cleaned.startswith(key + "_"):
            return group

    parts = [p for p in cleaned.split("_") if p and not p.isdigit()]
    if parts:
        first = parts[0]
        return mapping.get(first, first)
    return "general"


def parse_junit_groups(
    junit_path: Path,
    group_map: dict[str, str],
    file_group_map: dict[str, str] | None = None,
) -> tuple[dict | None, list[dict]]:
    if not junit_path.exists():
        return None, []
    try:
        tree = ET.parse(junit_path)
    except ET.ParseError:
        return None, []

    root = tree.getroot()
    cases = list(root.iter("testcase"))
    if not cases:
        return None, []

    fmap = file_group_map if file_group_map is not None else load_file_group_map()
    groups: dict[str, dict] = defaultdict(
        lambda: {"group": "", "passed": 0, "failed": 0, "errors": 0, "skipped": 0, "total": 0, "files": set()}
    )
    total_time = 0.0
    file_group_cache: dict[str, str | None] = {}

    for case in cases:
        classname = case.attrib.get("classname", "")
        file_attr = case.attrib.get("file", "") or file_from_classname(classname)
        test_name = case.attrib.get("name", "")
        try:
            total_time += float(case.attrib.get("time", "0") or 0)
        except ValueError:
            pass

        if file_attr not in file_group_cache:
            file_group_cache[file_attr] = (
                match_file_group(file_attr, fmap)
                or read_group_from_test_file(file_attr)
            )

        source_label = file_attr if file_attr else (classname.split(".")[-1] if classname else "general")
        group_name = (
            file_group_cache[file_attr]
            or infer_group_from_name(source_label, classname, test_name, group_map)
        )

        bucket = groups[group_name]
        bucket["group"] = group_name
        bucket["total"] += 1
        if file_attr:
            bucket["files"].add(Path(file_attr).name)

        if case.find("failure") is not None:
            bucket["failed"] += 1
        elif case.find("error") is not None:
            bucket["errors"] += 1
        elif case.find("skipped") is not None:
            bucket["skipped"] += 1
        else:
            bucket["passed"] += 1

    ordered = []
    for g in sorted(groups.values(), key=lambda x: x["group"]):
        executed = g["passed"] + g["failed"] + g["errors"]
        pass_rate = (g["passed"] / executed * 100.0) if executed else 0.0
        ordered.append(
            {
                "group": g["group"],
                "passed": g["passed"],
                "failed": g["failed"],
                "errors": g["errors"],
                "skipped": g["skipped"],
                "total": g["total"],
                "pass_rate": pass_rate,
                "files": sorted(g["files"]),
            }
        )

    title = (os.getenv("REPORT_TITLE") or os.getenv("TICKET_KEY") or "").strip() or REPORT_TYPES[ACTIVE["type"]]["title"]
    totals = {
        "title": title,
        "passed": sum(x["passed"] for x in ordered),
        "failed": sum(x["failed"] for x in ordered),
        "errors": sum(x["errors"] for x in ordered),
        "skipped": sum(x["skipped"] for x in ordered),
        "total": sum(x["total"] for x in ordered),
        "duration_sec": round(total_time, 1) if total_time > 0 else None,
    }
    executed = totals["passed"] + totals["failed"] + totals["errors"]
    totals["pass_rate"] = (totals["passed"] / executed * 100.0) if executed else 0.0
    return totals, ordered


def load_runs(path: Path) -> list[dict]:
    if not path.exists():
        return []
    runs = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            runs.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return runs


def parse_html_fallback(path: Path) -> dict | None:
    if not path.exists():
        return None
    html = path.read_text(encoding="utf-8", errors="ignore")

    def extract(pattern: str) -> int:
        m = re.search(pattern, html, re.IGNORECASE)
        return int(m.group(1)) if m else 0

    passed = extract(r"(\d+)\s*passed")
    failed = extract(r"(\d+)\s*failed")
    skipped = extract(r"(\d+)\s*skipped")
    errors = extract(r"(\d+)\s*error")
    total = passed + failed + skipped + errors
    if total == 0:
        return None
    executed = passed + failed + errors
    title = (os.getenv("REPORT_TITLE") or os.getenv("TICKET_KEY") or "").strip() or REPORT_TYPES[ACTIVE["type"]]["title"]
    return {
        "title": title,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "errors": errors,
        "total": total,
        "pass_rate": (passed / executed * 100.0) if executed else 0.0,
        "duration_sec": None,
    }


def normalize_run(run: dict) -> dict:
    passed = int(run.get("passed", 0))
    failed = int(run.get("failed", 0))
    skipped = int(run.get("skipped", 0))
    errors = int(run.get("errors", run.get("error", 0)))
    total = int(run.get("total") or (passed + failed + skipped + errors))
    executed = passed + failed + errors
    pass_rate = (passed / executed * 100.0) if executed else 0.0
    title = (os.getenv("REPORT_TITLE") or os.getenv("TICKET_KEY") or "").strip() or REPORT_TYPES[ACTIVE["type"]]["title"]
    return {
        "title": title,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "errors": errors,
        "total": total,
        "pass_rate": pass_rate,
        "duration_sec": run.get("duration_sec") or run.get("duration"),
        "timestamp": run.get("timestamp") or run.get("ran_at") or "",
    }


def resolve_report_link(report_path: Path) -> str:
    explicit_url = (os.getenv(f"{ACTIVE['type'].upper()}_REPORT_URL") or os.getenv("REPORT_URL") or "").strip()
    if explicit_url:
        return f"<{explicit_url}|Open HTML Report>"

    gh_server = os.getenv("GITHUB_SERVER_URL", "").strip()
    gh_repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    gh_run_id = os.getenv("GITHUB_RUN_ID", "").strip()
    if gh_server and gh_repo and gh_run_id:
        return f"<{gh_server}/{gh_repo}/actions/runs/{gh_run_id}|View CI Run & Artifacts>"

    ci_job_url = (os.getenv("CI_JOB_URL") or os.getenv("BUILD_URL") or "").strip()
    if ci_job_url:
        return f"<{ci_job_url}|View CI Report>"

    local_base = os.getenv("LOCAL_REPORT_BASE_URL", "").strip().rstrip("/")
    if local_base:
        rel = report_path.as_posix().lstrip("./")
        return f"<{local_base}/{rel}|Open Local Report>"

    return f"`{report_path}`"


def build_payload(current: dict, previous: dict | None, groups: list[dict], report_path: Path) -> dict:
    has_failures = (current["failed"] + current["errors"]) > 0
    status_badge = ":x: FAILED" if has_failures else ":white_check_mark: PASSED"

    summary_lines = [
        f"*Status:* {status_badge}",
        f"*Total:* {current['total']} | *Passed:* {current['passed']} | *Failed:* {current['failed']} | *Errors:* {current['errors']} | *Skipped:* {current['skipped']}",
        f"*Pass Rate:* {current['pass_rate']:.1f}%",
    ]

    if current.get("timestamp"):
        summary_lines.append(f"*Executed At:* {current['timestamp']}")

    if current.get("duration_sec") is not None:
        summary_lines.append(f"*Duration:* {current['duration_sec']}s")

    if previous is not None:
        delta = current["pass_rate"] - previous["pass_rate"]
        sign = "+" if delta >= 0 else ""
        summary_lines.append(
            f"*Vs Previous Run:* {previous['pass_rate']:.1f}% -> {current['pass_rate']:.1f}% ({sign}{delta:.1f}%)"
        )

    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": current["title"],
            },
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "\n".join(summary_lines),
            },
        },
    ]

    if groups:
        group_lines = []
        for g in groups:
            icon = ":x:" if (g["failed"] + g["errors"]) > 0 else ":white_check_mark:"
            files_note = f" ({', '.join(g['files'])})" if g.get("files") else ""
            group_lines.append(
                f"{icon} *{g['group']}:* {g['passed']}/{g['total']} passed | {g['failed']} failed, {g['errors']} errors, {g['skipped']} skipped{files_note}"
            )
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "*Module Breakdown:*\n" + "\n".join(group_lines),
                },
            }
        )

    context_parts = [f"Report: {resolve_report_link(report_path)}"]
    build_url = os.getenv("CI_JOB_URL") or os.getenv("BUILD_URL") or ""
    if build_url:
        context_parts.append(f"<{build_url}|View CI Run>")

    blocks.append(
        {
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": " | ".join(context_parts)}],
        }
    )

    return {"blocks": blocks}


def post_slack(webhook_url: str, payload: dict) -> None:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status >= 300:
                raise RuntimeError(f"Slack returned HTTP {resp.status}")
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Failed to send Slack message: {exc}") from exc


def choose_report_type(argv: list[str] | None = None) -> str | None:
    parser = argparse.ArgumentParser(description="Send the UI or API automation report to Slack.")
    parser.add_argument("--type", choices=sorted(REPORT_TYPES), help="Skip the menu and send this report")
    args = parser.parse_args(argv)
    if args.type:
        return args.type
    if not sys.stdin.isatty():  # CI or an agent: keep the original API behaviour
        return "api"

    print("Which report do you want to send to Slack?\n  1. UI\n  2. API\n  q. Cancel")
    choices = {"1": "ui", "ui": "ui", "2": "api", "api": "api"}
    while True:
        try:
            answer = input("Select 1 or 2: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if answer in ("q", "quit"):
            return None
        if answer in choices:
            return choices[answer]
        print("Please enter 1, 2 or q.")


def main() -> int:
    load_dotenv_if_present()

    report_type = choose_report_type()
    if report_type is None:
        print("Cancelled. Nothing was sent.")
        return 0
    ACTIVE["type"] = report_type
    label = report_type.upper()
    config = REPORT_TYPES[report_type]

    webhook_url = os.getenv("SLACK_WEBHOOK_URL", "").strip()
    history_path = Path(os.getenv(f"{label}_HISTORY_PATH") or config["history"])
    report_path = Path(os.getenv(f"{label}_REPORT_PATH") or config["report"])
    junit_path = Path(os.getenv(f"{label}_JUNIT_PATH") or config["junit"])

    if not webhook_url:
        print("SLACK_WEBHOOK_URL is not set in env or .env; skipping Slack notification.", file=sys.stderr)
        return 1

    # Ignore a JUnit file left over from an earlier run.
    if junit_path.exists() and history_path.exists():
        if history_path.stat().st_mtime - junit_path.stat().st_mtime > 60:
            print(f"{junit_path} is older than the latest run; sending totals without groups.", file=sys.stderr)
            junit_path = Path(os.devnull)

    junit_totals, groups = parse_junit_groups(junit_path, load_group_map(), load_file_group_map())
    runs = [normalize_run(run) for run in load_runs(history_path)]
    previous = runs[-2] if len(runs) >= 2 else None

    if junit_totals is None and report_type == "ui":
        print(f"No Module Breakdown: run the tests with --junitxml={config['junit']}", file=sys.stderr)

    if junit_totals is not None:
        current = junit_totals
    elif runs and runs[-1]["total"] > 0:
        current = runs[-1]
    else:
        current = parse_html_fallback(report_path)
    if previous is not None and previous["total"] == 0:
        previous = None

    # Never send a "PASSED" message for a run without results.
    if not current or current["passed"] + current["failed"] + current["errors"] + current["skipped"] == 0:
        print(f"No {label} test results found. Run the {label} tests first. Looked in:", file=sys.stderr)
        for path in (junit_path, history_path, report_path):
            print(f"  - {path}", file=sys.stderr)
        return 1

    post_slack(webhook_url, build_payload(current, previous, groups, report_path))
    print(
        f"Slack {label} automation report sent: {current['passed']} passed, {current['failed']} failed, "
        f"{current['errors']} errors, {current['skipped']} skipped."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
