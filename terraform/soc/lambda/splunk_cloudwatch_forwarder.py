import base64
import gzip
import json
import os
import ssl
import time
import urllib.error
import urllib.request


HEC_URL = os.environ["SPLUNK_HEC_URL"]
HEC_TOKEN = os.environ["SPLUNK_HEC_TOKEN"]
SPLUNK_INDEX = os.environ.get("SPLUNK_INDEX", "main")
SPLUNK_SOURCE = os.environ.get("SPLUNK_SOURCE", "aws:cloudwatchlogs")
SPLUNK_SOURCETYPE = os.environ.get("SPLUNK_SOURCETYPE", "aws:cloudwatchlogs")
VERIFY_SSL = os.environ.get("VERIFY_SSL", "false").lower() == "true"


def _post_to_splunk(payload):
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        HEC_URL,
        data=body,
        headers={
            "Authorization": f"Splunk {HEC_TOKEN}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    context = None if VERIFY_SSL else ssl._create_unverified_context()
    with urllib.request.urlopen(request, timeout=20, context=context) as response:
        return response.read().decode("utf-8")


def _forward_cloudwatch_logs(event):
    compressed = base64.b64decode(event["awslogs"]["data"])
    log_batch = json.loads(gzip.decompress(compressed))

    if log_batch.get("messageType") == "CONTROL_MESSAGE":
        return {"forwarded": 0, "messageType": "CONTROL_MESSAGE"}

    forwarded = 0
    for log_event in log_batch.get("logEvents", []):
        payload = {
            "time": log_event.get("timestamp", int(time.time() * 1000)) / 1000,
            "host": log_batch.get("owner"),
            "source": f"{SPLUNK_SOURCE}:{log_batch.get('logGroup')}:{log_batch.get('logStream')}",
            "sourcetype": "aws:cloudwatchlogs",
            "index": SPLUNK_INDEX,
            "event": {
                "aws_account_id": log_batch.get("owner"),
                "log_group": log_batch.get("logGroup"),
                "log_stream": log_batch.get("logStream"),
                "subscription_filters": log_batch.get("subscriptionFilters", []),
                "id": log_event.get("id"),
                "message": log_event.get("message"),
            },
        }
        _post_to_splunk(payload)
        forwarded += 1

    return {"forwarded": forwarded, "logGroup": log_batch.get("logGroup")}


def _forward_eventbridge(event):
    payload = {
        "time": time.time(),
        "host": event.get("account"),
        "source": f"{SPLUNK_SOURCE}:{event.get('source')}",
        "sourcetype": SPLUNK_SOURCETYPE,
        "index": SPLUNK_INDEX,
        "event": event,
    }
    _post_to_splunk(payload)
    return {
        "forwarded": 1,
        "source": event.get("source"),
        "detailType": event.get("detail-type"),
    }


def lambda_handler(event, context):
    try:
        if "awslogs" in event:
            return _forward_cloudwatch_logs(event)
        return _forward_eventbridge(event)
    except urllib.error.URLError as exc:
        raise RuntimeError(f"failed to send event to Splunk HEC: {exc}") from exc
