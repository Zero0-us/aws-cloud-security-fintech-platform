import gzip
import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

import boto3


HEC_URL = os.environ["SPLUNK_HEC_URL"]
HEC_TOKEN = os.environ["SPLUNK_HEC_TOKEN"]
SPLUNK_INDEX = os.environ.get("SPLUNK_INDEX", "main")
VERIFY_SSL = os.environ.get("VERIFY_SSL", "false").lower() == "true"
MAX_EVENTS_PER_OBJECT = int(os.environ.get("MAX_EVENTS_PER_OBJECT", "5000"))

s3 = boto3.client("s3")


def _post_to_splunk(payload):
    request = urllib.request.Request(
        HEC_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Splunk {HEC_TOKEN}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    context = None if VERIFY_SSL else ssl._create_unverified_context()
    with urllib.request.urlopen(request, timeout=20, context=context) as response:
        return response.read().decode("utf-8")


def _decode_body(body, key, content_encoding):
    if key.endswith(".gz") or content_encoding == "gzip":
        return gzip.decompress(body).decode("utf-8", errors="replace")
    return body.decode("utf-8", errors="replace")


def _source_type(key):
    lower_key = key.lower()
    if "cloudtrail" in lower_key:
        return "aws:cloudtrail"
    if "vpcflowlogs" in lower_key or "vpc-flow-logs" in lower_key:
        return "aws:vpcflow"
    if "config" in lower_key:
        return "aws:config"
    if "elasticloadbalancing" in lower_key or "/alb/" in lower_key:
        return "aws:elb:accesslogs"
    if "waflogs" in lower_key or "/waf/" in lower_key:
        return "aws:waf"
    if "eks" in lower_key:
        return "aws:eks:audit"
    return "aws:s3:log"


def _events_from_text(text):
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return [line for line in text.splitlines() if line.strip()]

    if isinstance(parsed, dict) and isinstance(parsed.get("Records"), list):
        return parsed["Records"]
    if isinstance(parsed, list):
        return parsed
    return [parsed]


def _forward_object(bucket, key):
    response = s3.get_object(Bucket=bucket, Key=key)
    body = response["Body"].read()
    text = _decode_body(body, key, response.get("ContentEncoding", ""))
    sourcetype = _source_type(key)
    events = _events_from_text(text)

    forwarded = 0
    for event in events[:MAX_EVENTS_PER_OBJECT]:
        payload = {
            "time": time.time(),
            "host": bucket,
            "source": f"s3://{bucket}/{key}",
            "sourcetype": sourcetype,
            "index": SPLUNK_INDEX,
            "event": {
                "s3_bucket": bucket,
                "s3_key": key,
                "message": event,
            },
        }
        _post_to_splunk(payload)
        forwarded += 1

    return {
        "bucket": bucket,
        "key": key,
        "sourcetype": sourcetype,
        "forwarded": forwarded,
        "truncated": len(events) > MAX_EVENTS_PER_OBJECT,
    }


def lambda_handler(event, context):
    results = []
    try:
        for record in event.get("Records", []):
            if record.get("eventSource") != "aws:s3":
                continue
            bucket = record["s3"]["bucket"]["name"]
            key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])
            results.append(_forward_object(bucket, key))
    except urllib.error.URLError as exc:
        raise RuntimeError(f"failed to send S3 log event to Splunk HEC: {exc}") from exc

    return {"processed": len(results), "results": results}
