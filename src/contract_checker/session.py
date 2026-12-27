"""The process of a command line session in AWS (started by scripts/cloud.sh).

Fetches the uploaded files into inbox/, then waits for a terminal to connect. It ends by itself after
SESSION_SECONDS, so a forgotten session stops costing money. The trace is saved to S3 on the way out.
Env: DOCUMENTS_BUCKET, SESSION_PREFIX (such as sessions/<id>/), SESSION_SECONDS (default 7200).
"""
import os
import signal
import sys
import time
from pathlib import Path

import boto3

from contract_checker.observability import event

ROOT = Path(__file__).resolve().parents[2]


def main():
    bucket, prefix = os.environ["DOCUMENTS_BUCKET"], os.environ["SESSION_PREFIX"]
    s3 = boto3.client("s3")
    inbox = ROOT / "inbox"
    inbox.mkdir(exist_ok=True)
    count = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix + "inbox/"):
        for item in page.get("Contents", []):
            s3.download_file(bucket, item["Key"], str(inbox / Path(item["Key"]).name))
            count += 1
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    event("session.ready", files=count)
    try:
        time.sleep(int(os.getenv("SESSION_SECONDS") or 7200))
    finally:
        trace = ROOT / "traces" / "chat.jsonl"
        if trace.is_file():
            s3.upload_file(str(trace), bucket, prefix + "chat.jsonl")


if __name__ == "__main__":
    main()
