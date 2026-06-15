#!/usr/bin/env python
"""Scan the repository for weak/approved cryptographic algorithm references."""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path


WEAK_PATTERNS = {
    "MD5": re.compile(r"\bMD5\b|hashlib\.md5|md5sum", re.IGNORECASE),
    "SHA-1": re.compile(r"\bSHA-?1\b|hashlib\.sha1|sha1sum", re.IGNORECASE),
    "DES": re.compile(r"\bDES\b|\b3DES\b|\bDESede\b|\bRC4\b", re.IGNORECASE),
}

APPROVED_PATTERNS = {
    "AES-256": re.compile(r"\bAES[-_ ]?256\b|AES256|SYMMETRIC_DEFAULT", re.IGNORECASE),
    "RSA-2048+": re.compile(r"RSA[_ -]?(2048|3072|4096)|RSA_2048|RSA_4096", re.IGNORECASE),
    "SHA-256+": re.compile(r"SHA[-_ ]?(256|384|512)|SHA256|SHA384|SHA512", re.IGNORECASE),
    "KMS": re.compile(r"\bKMS\b|aws_kms_key|aws:kms|kms_key_id", re.IGNORECASE),
}

TEXT_SUFFIXES = {
    ".tf",
    ".tfvars",
    ".yaml",
    ".yml",
    ".json",
    ".md",
    ".py",
    ".sh",
    ".ps1",
    ".tftpl",
}

SKIP_DIRS = {".git", ".terraform", "__pycache__", "reports", "secrets", "docs", "crypto"}


def iter_files(root: Path):
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() in TEXT_SUFFIXES:
            yield path


def scan(root: Path) -> dict:
    weak_findings = []
    approved_findings = []

    for path in iter_files(root):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        rel = str(path.relative_to(root)).replace("\\", "/")
        for line_no, line in enumerate(text.splitlines(), start=1):
            for name, pattern in WEAK_PATTERNS.items():
                if pattern.search(line):
                    weak_findings.append({"algorithm": name, "file": rel, "line": line_no, "text": line.strip()[:180]})
            for name, pattern in APPROVED_PATTERNS.items():
                if pattern.search(line):
                    approved_findings.append({"algorithm": name, "file": rel, "line": line_no, "text": line.strip()[:180]})

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo": str(root),
        "weak_algorithm_count": len(weak_findings),
        "approved_algorithm_count": len(approved_findings),
        "weak_algorithms": weak_findings,
        "approved_algorithms": approved_findings,
        "decision": "PASS" if not weak_findings else "ACTION_REQUIRED",
        "replacement_plan": {
            "MD5": "Replace with SHA-256 for non-secret integrity checks or HMAC-SHA256 when authenticity is required.",
            "SHA-1": "Replace with SHA-256/SHA-384/SHA-512. For certificates, use SHA256WITHRSA or stronger.",
            "DES/3DES/RC4": "Replace with AES-256-GCM for symmetric encryption and TLS 1.2/1.3 approved cipher suites.",
        },
        "approved_target_algorithms": [
            "AES-256-GCM for application data encryption",
            "AWS KMS SYMMETRIC_DEFAULT for envelope encryption and key lifecycle",
            "RSA-2048 or RSA-4096 with SHA-256/SHA-512 for PKI",
            "TLS 1.2/1.3 policies for in-transit encryption",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".")
    parser.add_argument("--output", default="reports/crypto_algorithm_audit.json")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    result = scan(root)
    output = root / args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"decision": result["decision"], "weak_algorithm_count": result["weak_algorithm_count"], "approved_algorithm_count": result["approved_algorithm_count"], "output": str(output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()

