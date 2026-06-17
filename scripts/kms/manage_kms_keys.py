#!/usr/bin/env python
"""Automate AWS KMS key create, encrypted data-key storage, rotation enablement, and disposal."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


DEFAULT_ALIAS = "alias/fin-prod-app-crypto-cmk"


def aws(args: list[str], region: str) -> dict | str:
    result = subprocess.run(["aws", "kms", *args, "--region", region], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    output = result.stdout.strip()
    if not output:
        return ""
    try:
        return json.loads(output)
    except json.JSONDecodeError:
        return output


def alias_name(value: str) -> str:
    return value if value.startswith("alias/") else f"alias/{value}"


def ensure_key(alias: str, region: str, description: str) -> dict:
    alias = alias_name(alias)
    try:
        metadata = aws(["describe-key", "--key-id", alias], region)
        key_id = metadata["KeyMetadata"]["KeyId"]
        created = False
    except RuntimeError as exc:
        if "NotFoundException" not in str(exc) and "InvalidArnException" not in str(exc):
            raise
        created_key = aws(
            [
                "create-key",
                "--description",
                description,
                "--key-usage",
                "ENCRYPT_DECRYPT",
                "--customer-master-key-spec",
                "SYMMETRIC_DEFAULT",
                "--tags",
                "TagKey=Project,TagValue=fintech",
                "TagKey=Purpose,TagValue=application-crypto",
            ],
            region,
        )
        key_id = created_key["KeyMetadata"]["KeyId"]
        aws(["create-alias", "--alias-name", alias, "--target-key-id", key_id], region)
        created = True

    aws(["enable-key-rotation", "--key-id", key_id], region)
    rotation = aws(["get-key-rotation-status", "--key-id", key_id], region)
    return {"alias": alias, "key_id": key_id, "created": created, "rotation_enabled": bool(rotation["KeyRotationEnabled"])}


def generate_data_key(alias: str, region: str, output: Path) -> dict:
    data_key = aws(["generate-data-key", "--key-id", alias_name(alias), "--key-spec", "AES_256"], region)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(data_key["CiphertextBlob"] + "\n", encoding="utf-8")
    return {"alias": alias_name(alias), "encrypted_data_key_file": str(output), "plaintext_key_stored": False}


def schedule_delete(key_id_or_alias: str, region: str, pending_window_days: int) -> dict:
    aws(["schedule-key-deletion", "--key-id", key_id_or_alias, "--pending-window-in-days", str(pending_window_days)], region)
    return {"key_id_or_alias": key_id_or_alias, "scheduled_deletion": True, "pending_window_days": pending_window_days}


def main() -> None:
    parser = argparse.ArgumentParser(description="KMS lifecycle automation for crypto optimization evidence")
    parser.add_argument("command", choices=["ensure-key", "generate-data-key", "schedule-delete"])
    parser.add_argument("--region", default="ap-northeast-2")
    parser.add_argument("--alias", default=DEFAULT_ALIAS)
    parser.add_argument("--description", default="Fintech platform application crypto KMS key")
    parser.add_argument("--output", default="secrets/encrypted-app-data-key.b64")
    parser.add_argument("--pending-window-days", type=int, default=30)
    args = parser.parse_args()

    if args.command == "ensure-key":
        result = ensure_key(args.alias, args.region, args.description)
    elif args.command == "generate-data-key":
        result = generate_data_key(args.alias, args.region, Path(args.output))
    else:
        result = schedule_delete(args.alias, args.region, args.pending_window_days)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"error={exc}", file=sys.stderr)
        sys.exit(1)
