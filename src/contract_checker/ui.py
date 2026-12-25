"""Local web page for running audits in parallel, here or on AWS.

Run: python -m contract_checker.ui   then open http://127.0.0.1:8000
local: audits run in threads on this machine; logs go to traces/ui.jsonl.
aws:   jobs go to the SQS queue, results come from S3, logs from CloudWatch.
       Needs AWS credentials and JOBS_QUEUE_URL, DOCUMENTS_BUCKET, LOG_GROUP (stack outputs).
Every job calls the real model, so it costs money.
"""
import json
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv

from contract_checker.agents.config import load_settings
from contract_checker.agents.llm import build_model
from contract_checker.agents.run import audit
from contract_checker.database import query

PORT = 8000
MAX_JOBS = 500
AWS_TIMEOUT = 1800  # seconds to wait for one job's result
TRACE_FILE = Path(__file__).resolve().parents[2] / "traces" / "ui.jsonl"
runs: dict[str, dict] = {}


def run_local(job, model, settings):
    job.update(status="running", started=time.time())
    usage = {}
    report = audit(job["invoice_id"], model, settings, lambda *a, **k: None,
                   {"run_id": job["run_id"], "job_id": job["job_id"]}, usage)
    finish(job, report, usage, (time.time() - job["started"]) * 1000)


def finish(job, report, usage, audit_ms):
    failed = report["summary"].startswith("Audit failed")
    job.update(status="failed" if failed else "done", verdict=report["verdict"], summary=report["summary"],
               usage=usage, audit_ms=round(audit_ms), total_ms=round((time.time() - job["submitted"]) * 1000))


def run_aws(job, sqs, s3):
    bucket = os.environ["DOCUMENTS_BUCKET"]
    key = f"results/{job['run_id']}/{job['job_id']}.json"
    job.update(status="queued", submitted=time.time())
    sqs.send_message(QueueUrl=os.environ["JOBS_QUEUE_URL"], MessageBody=json.dumps(
        {k: job[k] for k in ("run_id", "job_id", "invoice_id")}))
    while time.time() - job["submitted"] < AWS_TIMEOUT:
        if s3.list_objects_v2(Bucket=bucket, Prefix=key).get("KeyCount"):
            result = json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
            job["queue_ms"] = round((result["started_at"] - job["submitted"]) * 1000)
            return finish(job, result["report"], result["usage"], result["audit_ms"])
        time.sleep(3)
    job.update(status="failed", summary=f"no result after {AWS_TIMEOUT} seconds")


def start_run(target: str, invoice_ids: list[str], copies: int, concurrency: int) -> str:
    total = len(invoice_ids) * copies
    if target not in ("local", "aws") or not 0 < total <= MAX_JOBS or not 0 < concurrency <= 100:
        raise ValueError(f"need local or aws, 1-{MAX_JOBS} jobs and concurrency 1-100")
    if target == "local":
        settings = load_settings()
        work, args = run_local, (build_model(settings), settings)
    else:
        import boto3
        missing = [n for n in ("JOBS_QUEUE_URL", "DOCUMENTS_BUCKET") if not os.getenv(n)]
        if missing:
            raise ValueError(f"set {', '.join(missing)} in .env")
        work, args = run_aws, (boto3.client("sqs"), boto3.client("s3"))
    run_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    jobs = [{"run_id": run_id, "job_id": f"{run_id}-{n:03}", "invoice_id": i, "status": "waiting"}
            for n, i in enumerate(invoice_ids * copies, 1)]
    run = runs[run_id] = {"run_id": run_id, "target": target, "concurrency": concurrency,
                          "started": time.time(), "finished": None, "jobs": jobs}

    def one(job):
        job["submitted"] = time.time()
        try:
            work(job, *args)
        except Exception as e:
            job.update(status="failed", summary=f"{type(e).__name__}: {e}")

    def everything():
        with ThreadPoolExecutor(concurrency) as pool:
            list(pool.map(one, jobs))
        run["finished"] = time.time()

    threading.Thread(target=everything, daemon=True).start()
    return run_id


def percentile(values: list, p: float):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(p * len(ordered) + 0.5) - 1))] if ordered else None


def status(run_id: str) -> dict:
    run = runs[run_id]
    jobs = [dict(j) for j in run["jobs"]]
    finished = [j for j in jobs if j["status"] in ("done", "failed")]
    seconds = (run["finished"] or time.time()) - run["started"]
    summary = {"jobs": len(jobs), "finished": len(finished),
               "failed": sum(j["status"] == "failed" for j in jobs), "elapsed_s": round(seconds, 1),
               "audits_per_minute": round(len(finished) / seconds * 60, 1) if seconds else 0,
               "total_tokens": sum((j.get("usage") or {}).get("total_tokens", 0) for j in jobs)}
    for name in ("audit_ms", "total_ms", "queue_ms"):
        values = [j[name] for j in jobs if j["status"] == "done" and name in j]
        if values:
            summary[f"{name[:-3]}_p50_ms"] = percentile(values, 0.5)
            summary[f"{name[:-3]}_p95_ms"] = percentile(values, 0.95)
    return {**run, "jobs": jobs, "summary": summary}


def job_log(run_id: str, job_id: str) -> str:
    """Every log line of one job, in time order."""
    run = runs[run_id]
    if job_id not in {j["job_id"] for j in run["jobs"]}:
        raise ValueError("unknown job")
    if run["target"] == "local":
        with open(TRACE_FILE) as f:
            return "".join(line for line in f if json.loads(line).get("job_id") == job_id)
    import boto3
    pages = boto3.client("logs").get_paginator("filter_log_events").paginate(
        logGroupName=os.environ["LOG_GROUP"], startTime=int(run["started"] * 1000),
        filterPattern=f'{{ $.job_id = "{job_id}" }}')
    return "\n".join(e["message"] for page in pages for e in page["events"])


PAGE = """<!doctype html><meta charset=utf-8><title>Audit load test</title>
<style>body{font:14px system-ui;margin:24px}select,input,button{font:inherit;margin-right:12px}
table{border-collapse:collapse;margin-top:12px}td,th{border:1px solid #ccc;padding:4px 8px;text-align:left}
pre{background:#f4f4f4;padding:12px;white-space:pre-wrap;word-break:break-word}</style>
<h2>Audit load test</h2>
<p><select id=inv multiple size=10></select></p>
<p>Target <select id=target><option>local<option>aws</select>
Copies of each <input id=copies type=number value=1 min=1 style=width:60px>
In parallel <input id=conc type=number value=5 min=1 max=100 style=width:60px>
<button id=go>Run</button></p>
<p>On aws, real parallelism is also limited by worker tasks &times; worker concurrency.</p>
<pre id=sum></pre><table id=jobs></table><pre id=log></pre>
<script>
const $=id=>document.getElementById(id); let run, timer;
async function get(u){const r=await fetch(u); if(!r.ok) throw Error(await r.text()); return r}
get('/invoices').then(r=>r.json()).then(l=>l.forEach(i=>$('inv').add(new Option(i))));
$('go').onclick=async()=>{
  const ids=[...$('inv').selectedOptions].map(o=>o.value), n=ids.length*+$('copies').value;
  if(!n) return alert('Select at least one invoice');
  if(!confirm(`Run ${n} real model audits?`)) return;
  const r=await fetch('/run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(
    {target:$('target').value,invoice_ids:ids,copies:+$('copies').value,concurrency:+$('conc').value})});
  if(!r.ok) return alert(await r.text());
  run=(await r.json()).run_id; clearInterval(timer); timer=setInterval(show,2000); show();
};
async function show(){
  const s=await (await get('/status?run='+run)).json();
  $('sum').textContent=Object.entries(s.summary).map(([k,v])=>k+': '+v).join('\\n');
  const cols=['job_id','invoice_id','status','verdict','queue_ms','audit_ms','total_ms','tokens','summary'];
  $('jobs').replaceChildren();
  const head=$('jobs').insertRow(); cols.concat('log').forEach(c=>head.insertCell().textContent=c);
  for(const j of s.jobs){
    const row=$('jobs').insertRow();
    cols.forEach(c=>row.insertCell().textContent=(c=='tokens'?j.usage?.total_tokens:j[c])??'');
    const b=document.createElement('button'); b.textContent='show';
    b.onclick=async()=>{try{$('log').textContent=await (await get(`/log?run=${run}&job=${j.job_id}`)).text()}
      catch(e){$('log').textContent=e.message}};
    row.insertCell().append(b);
  }
  if(s.finished) clearInterval(timer);
}
</script>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, body: str, content_type="application/json", code=200):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_safely(self, action):
        # Only this machine's own page may use the server (blocks other sites reaching localhost).
        if self.headers.get("Host") not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
            return self.reply("forbidden", "text/plain", 403)
        try:
            action()
        except Exception as e:
            self.reply(f"{type(e).__name__}: {e}", "text/plain", 400)

    def do_GET(self):
        def action():
            url = urlparse(self.path)
            args = {k: v[0] for k, v in parse_qs(url.query).items()}
            if url.path == "/":
                self.reply(PAGE, "text/html")
            elif url.path == "/invoices":
                self.reply(json.dumps([r["invoice_id"] for r in
                                       query("SELECT invoice_id FROM invoices ORDER BY invoice_id")]))
            elif url.path == "/status":
                self.reply(json.dumps(status(args["run"])))
            elif url.path == "/log":
                self.reply(job_log(args["run"], args["job"]), "text/plain")
            else:
                self.reply("not found", "text/plain", 404)
        self.handle_safely(action)

    def do_POST(self):
        def action():
            if self.path != "/run" or self.headers.get("Content-Type") != "application/json":
                return self.reply("not found", "text/plain", 404)
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.reply(json.dumps({"run_id": start_run(body["target"], body["invoice_ids"],
                                                       int(body["copies"]), int(body["concurrency"]))}))
        self.handle_safely(action)


def main():
    load_dotenv()
    TRACE_FILE.parent.mkdir(exist_ok=True)
    os.environ.setdefault("TRACE_FILE", str(TRACE_FILE))
    os.environ.setdefault("TRACE_STDERR", "off")
    globals()["TRACE_FILE"] = Path(os.environ["TRACE_FILE"])
    print(f"open http://127.0.0.1:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
