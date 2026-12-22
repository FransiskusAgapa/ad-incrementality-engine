"""
privacy_scan.py  -  stops private things from reaching a public repository.

It reads every file that git tracks and fails if it finds any of these:
    1. a 12-digit number that looks like an AWS account number
    2. a personal email address
    3. the address (ARN) of a real identity in an AWS account
    4. a private study note marker
    5. a file type that must never be committed (data, trained models, Terraform state or variables)
    6. a script that tells the reader to ask an assistant for help
    7. a Markdown file that mentions a certification

The same scan runs in two places: by hand before a commit, and on GitHub on every push.
A check that only runs when someone remembers it is a check that gets skipped.

Run from the project root:
    python ops/privacy_scan.py
Exit code 0 means clean. Exit code 1 means something was found, and each finding is printed.
"""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
THIS_FILE = "ops/privacy_scan.py"          # holds the patterns themselves, so it is not scanned for them
WORKFLOWS = ".github/"                      # the workflow only calls this script

FORBIDDEN_FILES = re.compile(r"(\.tfstate(\..*)?$|\.tfvars$|(^|/)tfplan$|(^|/)\.terraform/|^data/|^models/|\.joblib$|\.npy$|\.parquet$)")

TEXT_RULES = [
    ("looks like an AWS account number", re.compile(r"(?<![\d.\-:])\d{12}(?![\d.])")),
    ("personal email address", re.compile(r"[A-Za-z0-9._%+-]+@(gmail|outlook|yahoo|hotmail|icloud)\.[a-z]+|[A-Za-z0-9._%+-]+@[a-z]+\.edu", re.IGNORECASE)),
    ("address of a real AWS identity", re.compile(r"arn:aws:(iam|sts)::\d{12}")),
    ("private study note marker", re.compile("EASY" + " " + "TRAP")),
]
CODE_FOLDERS = ("ops/", "scripts/", "pipeline/", "serving/", "infra/", "tests/")
ASSISTANT = re.compile(r"\b(claude|chatgpt|copilot|gemini)\b", re.IGNORECASE)
CERTIFICATION = re.compile(r"certif|\bcerts?\b|\bexam\b|\b(AIF|DVA|MLA|DOP|SAP|SAA|CLF)\b|-C0\d|study guide", re.IGNORECASE)

# Numbers that are 12 digits long for an ordinary reason.
ALLOWED_NUMBERS = {"111122223333", "123456789012"}   # the made-up account numbers AWS uses in its own examples
SKIP_NUMBER_CHECK = ("infra/.terraform.lock.hcl", "requirements.txt")


def tracked_files() -> list[str]:
    listed = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [line for line in listed.splitlines() if line]


def main() -> int:
    findings = []
    for name in tracked_files():
        if FORBIDDEN_FILES.search(name) and not name.endswith(".example"):
            findings.append(f"{name}: this kind of file must not be committed")
            continue
        if name == THIS_FILE or name.startswith(WORKFLOWS):
            continue
        try:
            text = (ROOT / name).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue                     # pictures and other non-text files, or a file deleted but not yet committed
        for number, line in enumerate(text.splitlines(), start=1):
            for label, pattern in TEXT_RULES:
                match = pattern.search(line)
                if not match:
                    continue
                if label.startswith("looks like") and (name in SKIP_NUMBER_CHECK or match.group(0) in ALLOWED_NUMBERS):
                    continue
                findings.append(f"{name} line {number}: {label}")
            if name.startswith(CODE_FOLDERS) and ASSISTANT.search(line):
                findings.append(f"{name} line {number}: a script names an assistant")
            if name.endswith(".md") and CERTIFICATION.search(line):
                findings.append(f"{name} line {number}: a Markdown file mentions a certification")

    if findings:
        print(f"PRIVACY SCAN FAILED: {len(findings)} finding(s). The matching text is not printed, on purpose.")
        for finding in findings:
            print("  " + finding)
        return 1
    print(f"PRIVACY SCAN CLEAN: {len(tracked_files())} tracked files read.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
