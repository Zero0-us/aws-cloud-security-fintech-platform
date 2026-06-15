#!/usr/bin/env python
"""Benchmark weak legacy crypto versus approved replacements."""
from __future__ import annotations

import csv
import hashlib
import hmac
import os
import time
from pathlib import Path
from statistics import mean, quantiles

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except Exception:  # pragma: no cover
    AESGCM = None


ROOT = Path(__file__).resolve().parents[2]
PAYLOAD = (b"fintech-sensitive-payload:" + os.urandom(96)) * 8
HMAC_KEY_WEAK = b"weak-key"
HMAC_KEY_STRONG = os.urandom(32)
AES_KEY = os.urandom(32)


def summarize(name: str, iterations: int, samples_ms: list[float], cpu_seconds: float) -> dict[str, str]:
    avg = mean(samples_ms)
    p95 = quantiles(samples_ms, n=20)[18] if len(samples_ms) >= 20 else max(samples_ms)
    return {
        "name": name,
        "iterations": str(iterations),
        "avg_ms": f"{avg:.6f}",
        "p95_ms": f"{p95:.6f}",
        "ops_per_sec": f"{1000 / avg:.2f}" if avg else "0.00",
        "cpu_sec": f"{cpu_seconds:.6f}",
    }


def measure(name: str, iterations: int, fn) -> dict[str, str]:
    samples = []
    cpu_start = time.process_time()
    for _ in range(iterations):
        started = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - started) * 1000)
    return summarize(name, iterations, samples, time.process_time() - cpu_start)


def legacy_md5_digest() -> bytes:
    return hashlib.md5(PAYLOAD).digest()


def legacy_sha1_digest() -> bytes:
    return hashlib.sha1(PAYLOAD).digest()


def approved_hmac_sha256_weak_secret() -> bytes:
    return hmac.new(HMAC_KEY_WEAK, PAYLOAD, hashlib.sha256).digest()


def approved_hmac_sha256_strong_secret() -> bytes:
    return hmac.new(HMAC_KEY_STRONG, PAYLOAD, hashlib.sha256).digest()


def approved_aes_256_gcm_roundtrip() -> bytes:
    if AESGCM is None:
        raise RuntimeError("cryptography package is required for AES-256-GCM benchmark")
    aesgcm = AESGCM(AES_KEY)
    nonce = os.urandom(12)
    ciphertext = aesgcm.encrypt(nonce, PAYLOAD, b"benchmark")
    return aesgcm.decrypt(nonce, ciphertext, b"benchmark")


def main() -> None:
    iterations = int(os.getenv("CRYPTO_BENCHMARK_ITERATIONS", "5000"))
    aes_iterations = int(os.getenv("CRYPTO_AES_BENCHMARK_ITERATIONS", str(iterations)))
    rows = [
        measure("before_md5_digest_legacy", iterations, legacy_md5_digest),
        measure("before_sha1_digest_legacy", iterations, legacy_sha1_digest),
        measure("after_hmac_sha256_weak_secret", iterations, approved_hmac_sha256_weak_secret),
        measure("after_hmac_sha256_strong_32byte_secret", iterations, approved_hmac_sha256_strong_secret),
    ]
    if AESGCM is not None:
        rows.append(measure("after_aes_256_gcm_encrypt_decrypt", aes_iterations, approved_aes_256_gcm_roundtrip))
    else:
        rows.append(
            {
                "name": "after_aes_256_gcm_encrypt_decrypt",
                "iterations": "0",
                "avg_ms": "SKIPPED",
                "p95_ms": "SKIPPED",
                "ops_per_sec": "SKIPPED",
                "cpu_sec": "SKIPPED",
            }
        )

    out = ROOT / "reports" / "crypto_benchmark_results.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    for row in rows:
        print(row)
    print(f"wrote={out}")


if __name__ == "__main__":
    main()
