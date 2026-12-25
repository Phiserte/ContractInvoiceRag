"""Queue worker: take audit jobs from SQS, run them in parallel, write each result to S3.

Run: python -m contract_checker.worker
Env: JOBS_QUEUE_URL, DOCUMENTS_BUCKET, WORKER_CONCURRENCY (audits at once in this task, default 4).
Message body: {"run_id": ..., "job_id": ..., "invoice_id": ...}
"""
import json
import os
import signal
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

import boto3

from contract_checker.agents.config import load_settings
from contract_checker.agents.llm import build_model
from contract_checker.agents.run import audit
from contract_checker.observability import event, span

VISIBILITY = 900  # seconds; renewed while the job is running


def main():
    queue, bucket = os.environ["JOBS_QUEUE_URL"], os.environ["DOCUMENTS_BUCKET"]
    size = int(os.getenv("WORKER_CONCURRENCY") or 4)
    settings = load_settings()
    model = build_model(settings)
    sqs, s3 = boto3.client("sqs"), boto3.client("s3")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())

    def handle(message):
        job = json.loads(message["Body"])
        labels = {"run_id": job["run_id"], "job_id": job["job_id"]}
        with span("job", bind=labels, invoice_id=job["invoice_id"],
                  attempt=int(message["Attributes"]["ApproximateReceiveCount"])):
            started_at, started = time.time(), time.perf_counter()
            usage = {}
            report = audit(job["invoice_id"], model, settings, lambda *a, **k: None, labels, usage)
            s3.put_object(Bucket=bucket, Key=f"results/{job['run_id']}/{job['job_id']}.json",
                          ContentType="application/json", Body=json.dumps({
                              **job, "report": report, "usage": usage, "started_at": started_at,
                              "audit_ms": round((time.perf_counter() - started) * 1000, 1)}))
            sqs.delete_message(QueueUrl=queue, ReceiptHandle=message["ReceiptHandle"])

    event("worker.start", concurrency=size, provider=settings.provider, configured_model=settings.model_name)
    running: dict = {}  # future -> message
    renewed = time.monotonic()
    with ThreadPoolExecutor(size) as pool:
        while running or not stop.is_set():
            if len(running) < size and not stop.is_set():
                reply = sqs.receive_message(QueueUrl=queue, MaxNumberOfMessages=min(10, size - len(running)),
                                            WaitTimeSeconds=1 if running else 20, VisibilityTimeout=VISIBILITY,
                                            AttributeNames=["ApproximateReceiveCount"])
                for message in reply.get("Messages", []):
                    running[pool.submit(handle, message)] = message
            if running:
                done, _ = wait(running, timeout=1, return_when=FIRST_COMPLETED)
                for future in done:
                    running.pop(future)
                    if error := future.exception():  # the message stays and is delivered again
                        event("job.failed", error=f"{type(error).__name__}: {error}")
            if running and time.monotonic() - renewed > 60:
                for message in running.values():
                    sqs.change_message_visibility(QueueUrl=queue, ReceiptHandle=message["ReceiptHandle"],
                                                  VisibilityTimeout=VISIBILITY)
                renewed = time.monotonic()


if __name__ == "__main__":
    main()
