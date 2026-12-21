#!/usr/bin/env python3
import json
import os
import re
import sys
from dotenv import dotenv_values

REQUIRED_FIELDS = [
    "parent_story",
    "summary",
    "repro_steps",
    "expected_result",
    "actual_result",
    "testcase_impacted",
    "error_logs",
]

SENSITIVE_ENV_KEYS = {
    "JIRA_API_TOKEN",
    "APP_PASSWORD",
    "APP_EMAIL",
    "JIRA_EMAIL",
    "GITHUB_EMAIL",
}

SECRET_PATTERNS = [
    re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(r"(password|passwd|secret|api_key|token)\s*[:=]\s*['\"]?[^\s'\"]{4,}", re.IGNORECASE),
]


def validate_bug_payload(payload_path: str) -> None:
    if not os.path.isfile(payload_path):
        sys.exit(f"GATE BLOCKED: Payload file not found: {payload_path}")

    with open(payload_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    # 1. Required fields check
    missing = [k for k in REQUIRED_FIELDS if not data.get(k)]
    if missing:
        sys.exit(f"GATE BLOCKED: Missing or empty required fields: {', '.join(missing)}")

    # 2. Check populated sensitive keys from .env
    raw_text = json.dumps(data)
    env_vals = dotenv_values(".env")
    for key in SENSITIVE_ENV_KEYS:
        val = (env_vals.get(key) or "").strip()
        if len(val) >= 4 and val in raw_text:
            sys.exit(f"GATE BLOCKED: Unmasked .env value ({key}) detected in {payload_path}")

    for pattern in SECRET_PATTERNS:
        if pattern.search(raw_text):
            sys.exit(f"GATE BLOCKED: Potential secret/token pattern detected in {payload_path}")

    # 3. Screenshot existence check for Playwright UI bugs
    labels = [lbl.lower() for lbl in data.get("labels", [])]
    screenshot = data.get("screenshot_path", "").strip()
    if "playwright" in labels or screenshot:
        if not screenshot or not os.path.isfile(screenshot) or os.path.getsize(screenshot) == 0:
            sys.exit(f"GATE BLOCKED: Missing or empty screenshot file: '{screenshot}'")

    # 4. Duplicate bug check against existing local bug JSONs
    parent = data["parent_story"].strip()
    tc_impacted = data["testcase_impacted"].strip()
    jira_dir = os.path.dirname(payload_path) or "jira-data"
    if os.path.isdir(jira_dir):
        for fname in os.listdir(jira_dir):
            full_path = os.path.join(jira_dir, fname)
            if full_path == payload_path or not fname.endswith(".json") or "-bug-" not in fname:
                continue
            try:
                with open(full_path, "r", encoding="utf-8") as existing_f:
                    existing = json.load(existing_f)
                if (
                    existing.get("parent_story", "").strip() == parent
                    and existing.get("testcase_impacted", "").strip() == tc_impacted
                    and "--force" not in sys.argv
                ):
                    sys.exit(
                        f"GATE BLOCKED: Duplicate bug for {parent} ({tc_impacted}) already exists in {fname}. "
                        "Pass --force to override."
                    )
            except (json.JSONDecodeError, OSError):
                continue

    print(f"GATE PASSED: {payload_path}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Usage: python scripts/bug_gate.py <path-to-bug-json> [--force]")
    validate_bug_payload(sys.argv[1])
