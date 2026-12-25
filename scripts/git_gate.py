#!/usr/bin/env python3
import ast
import os
import re
import subprocess
import sys
from dotenv import dotenv_values

FORBIDDEN_FILE_PATTERNS = [
    re.compile(r"^\.env(?!.*\.example$)(\.|$)"),  # .example files are allowed
    re.compile(r"^\.venv/"),
    re.compile(r"^__pycache__/"),
    re.compile(r"^\.pytest_cache/"),
    re.compile(r"^automation/"),
    re.compile(r"^reports/"),
    re.compile(r"(^|/)~\$"),
    re.compile(r"(^|/)\.DS_Store$"),
]

FORBIDDEN_CALLS = {"sleep", "wait_for_timeout"}
SLEEP_ALLOWED_FILES = {"automation/core/otp_source.py", "automation/core/otp_provider.py"}  # wait for an OTP
ENV_FILES = (".env", ".env.test-accounts")


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True)


def check_branch() -> None:
    branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()
    if branch == "main" and "--allow-direct-main" not in sys.argv:
        sys.exit("GATE BLOCKED: Direct commits/pushes on 'main' are blocked. Use a feat/<TICKET>-qa branch.")


def check_files() -> None:
    staged = run(["git", "diff", "--cached", "--name-only"]).stdout.splitlines()
    unpushed = run(["git", "diff", "origin/main..HEAD", "--name-only"]).stdout.splitlines()
    all_files = set(staged + unpushed)

    for path in all_files:
        for pat in FORBIDDEN_FILE_PATTERNS:
            if pat.search(path):
                sys.exit(f"GATE BLOCKED: Forbidden file in staged/unpushed changes: {path}")


def check_secrets_in_diff() -> None:
    staged_diff = run(["git", "diff", "--cached", "-U0"]).stdout
    unpushed_diff = run(["git", "diff", "origin/main..HEAD", "-U0"]).stdout
    combined_diff = f"{staged_diff}\n{unpushed_diff}"

    added_lines = [
        line[1:] for line in combined_diff.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    ]
    added_text = "\n".join(added_lines)

    for env_file in ENV_FILES:
        for key, val in dotenv_values(env_file).items():
            clean_val = (val or "").strip()
            if len(clean_val) >= 4 and clean_val in added_text:
                sys.exit(f"GATE BLOCKED: Hardcoded {env_file} value ({key}) found in diff. Read it from {env_file}.")

    # URL rule applies only to added lines in automation/**/*.py
    py_pathspec = ":(glob)automation/**/*.py"
    py_diff = (
        run(["git", "diff", "--cached", "-U0", "--", py_pathspec]).stdout
        + "\n"
        + run(["git", "diff", "origin/main..HEAD", "-U0", "--", py_pathspec]).stdout
    )
    py_added = "\n".join(
        line[1:] for line in py_diff.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )
    if re.search(r"https?://[^\s'\"]+", py_added):
        sys.exit("GATE BLOCKED: Hardcoded URL (http:// or https://) detected in diff. Read from .env.test-accounts.")


def audit_python_ast() -> None:
    seen_test_ids: dict[str, str] = {}
    for root, _, files in os.walk("automation"):
        for fname in files:
            if not fname.endswith(".py"):
                continue
            fpath = os.path.join(root, fname)
            with open(fpath, "r", encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=fpath)

            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    func_name = ""
                    if isinstance(node.func, ast.Attribute):
                        func_name = node.func.attr
                    elif isinstance(node.func, ast.Name):
                        func_name = node.func.id

                    sleep_allowed = func_name == "sleep" and fpath.replace(os.sep, "/") in SLEEP_ALLOWED_FILES
                    if func_name in FORBIDDEN_CALLS and not sleep_allowed:
                        sys.exit(f"GATE BLOCKED: Forbidden static wait '{func_name}()' in {fpath}:{node.lineno}")

                    if func_name == "locator":
                        sys.exit(
                            f"GATE BLOCKED: Raw '.locator()' call in {fpath}:{node.lineno}. "
                            "Use get_by_role, get_by_label, get_by_placeholder, or get_by_test_id."
                        )

                if isinstance(node, ast.FunctionDef):
                    tc_id = None
                    if node.name.startswith("test_tc_"):
                        tc_id = "_".join(node.name.split("_")[:3])
                    elif node.name.startswith("test_api_"):
                        # One API-TC can have several tests, so only an identical name is a duplicate.
                        tc_id = node.name

                    if tc_id:
                        key = f"{os.path.basename(fpath)}::{tc_id}"
                        if key in seen_test_ids:
                            sys.exit(f"GATE BLOCKED: Duplicate test case ID '{tc_id}' in {fpath}:{node.lineno}")
                        seen_test_ids[key] = fpath


def check_pytest_collection() -> None:
    res = run([".venv/bin/pytest", "-c", "automation/pytest.ini", "--collect-only", "-q"])
    if res.returncode != 0:
        sys.exit(f"GATE BLOCKED: Pytest collection failed:\n{res.stdout}\n{res.stderr}")


if __name__ == "__main__":
    check_branch()
    check_files()
    check_secrets_in_diff()
    if os.path.isdir("automation"):
        audit_python_ast()
        check_pytest_collection()
    print("GATE PASSED: Git hygiene, secret scan, SDET AST audit, and pytest collection succeeded.")
