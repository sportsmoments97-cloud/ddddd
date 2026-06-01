import time
import random
import threading
import uuid
import re
from flask import Flask, render_template_string, request, jsonify

app = Flask(__name__)

jobs = {}
job_lock = threading.Lock()

VIEW_TARGET = 1000
BATCH_SIZE = 10
THREAD_WORKERS = 5
REQUEST_TIMEOUT = 30

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:126.0) Gecko/20100101 Firefox/126.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36 Edg/125.0.0.0",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (iPad; CPU OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/125.0.6422.80 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 OPR/110.0.0.0",
]

try:
    import requests as req_lib
except ImportError:
    req_lib = None


def get_random_headers():
    return {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Cache-Control": "max-age=0",
    }


def send_view(url, job_id, view_num):
    try:
        headers = get_random_headers()
        session = req_lib.Session()
        session.max_redirects = 5

        resp = session.get(
            url,
            headers=headers,
            timeout=REQUEST_TIMEOUT,
            allow_redirects=True,
        )

        tiktok_api = "https://www.tiktok.com/api/v1/"
        if resp.status_code == 200:
            watch_time = random.uniform(15, 60)
            time.sleep(min(watch_time, 5))

            video_id_match = re.search(r"/video/(\d+)", url)
            if video_id_match:
                video_id = video_id_match.group(1)
                detail_headers = get_random_headers()
                detail_headers["Referer"] = url
                detail_headers["Accept"] = "application/json, text/plain, */*"

                try:
                    session.get(
                        f"{tiktok_api}video/detail/?itemId={video_id}",
                        headers=detail_headers,
                        timeout=15,
                        allow_redirects=True,
                    )
                except Exception:
                    pass

            with job_lock:
                if job_id in jobs:
                    jobs[job_id]["completed"] += 1
            return True
        else:
            with job_lock:
                if job_id in jobs:
                    jobs[job_id]["failed"] += 1
            return False
    except Exception:
        with job_lock:
            if job_id in jobs:
                jobs[job_id]["failed"] += 1
        return False


def worker_thread(url, job_id, views_to_send):
    for i in range(views_to_send):
        with job_lock:
            if job_id not in jobs or jobs[job_id].get("cancelled"):
                return
            current = jobs[job_id]["completed"] + jobs[job_id]["failed"]
            if current >= jobs[job_id]["target"]:
                return

        send_view(url, job_id, i)
        time.sleep(random.uniform(0.3, 1.5))

    with job_lock:
        if job_id in jobs:
            jobs[job_id]["finished"] = True


def start_job(url):
    job_id = str(uuid.uuid4())[:8]

    with job_lock:
        jobs[job_id] = {
            "url": url,
            "target": VIEW_TARGET,
            "completed": 0,
            "failed": 0,
            "finished": False,
            "cancelled": False,
        }

    views_per_worker = VIEW_TARGET // THREAD_WORKERS
    remainder = VIEW_TARGET % THREAD_WORKERS

    for i in range(THREAD_WORKERS):
        count = views_per_worker + (1 if i < remainder else 0)
        t = threading.Thread(target=worker_thread, args=(url, job_id, count))
        t.daemon = True
        t.start()

    return job_id


@app.route("/")
def index():
    return render_template_string(HTML_TEMPLATE)


@app.route("/api/start", methods=["POST"])
def api_start():
    if req_lib is None:
        return jsonify({"error": "requests library not installed"}), 500

    data = request.get_json()
    url = data.get("url", "").strip() if data else ""

    if not url or "tiktok.com" not in url:
        return jsonify({"error": "Invalid TikTok URL"}), 400

    if not url.startswith("http"):
        url = "https://" + url

    job_id = start_job(url)
    return jsonify({"job_id": job_id, "target": VIEW_TARGET})


@app.route("/api/status/<job_id>")
def api_status(job_id):
    with job_lock:
        if job_id not in jobs:
            return jsonify({"error": "Job not found"}), 404
        job = jobs[job_id]
        return jsonify({
            "job_id": job_id,
            "url": job["url"],
            "target": job["target"],
            "completed": job["completed"],
            "failed": job["failed"],
            "total_sent": job["completed"] + job["failed"],
            "finished": job["finished"],
        })


@app.route("/api/cancel/<job_id>", methods=["POST"])
def api_cancel(job_id):
    with job_lock:
        if job_id in jobs:
            jobs[job_id]["cancelled"] = True
    return jsonify({"ok": True})


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>TikTok View Bot</title>
<style>
* { margin:0; padding:0; box-sizing:border-box; }
body { background:#0a0a0a; color:#e0e0e0; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; min-height:100vh; display:flex; align-items:center; justify-content:center; }
.container { max-width:520px; width:90%; padding:40px; background:#111; border-radius:16px; border:1px solid #222; box-shadow:0 0 60px rgba(255,0,80,.08); }
h1 { font-size:24px; font-weight:700; color:#fff; margin-bottom:6px; }
.sub { color:#888; font-size:13px; margin-bottom:28px; }
.input-group { margin-bottom:20px; }
label { display:block; font-size:13px; color:#aaa; margin-bottom:8px; font-weight:500; }
input[type=text] { width:100%; padding:12px 14px; background:#1a1a1a; border:1px solid #333; border-radius:10px; color:#fff; font-size:15px; outline:none; transition:border .2s; }
input[type=text]:focus { border-color:#ff0050; }
.btn { width:100%; padding:14px; background:linear-gradient(135deg,#ff0050,#ff2d78); border:none; border-radius:10px; color:#fff; font-size:16px; font-weight:600; cursor:pointer; transition:opacity .2s; }
.btn:hover { opacity:.9; }
.btn:disabled { opacity:.4; cursor:not-allowed; }
.status { margin-top:28px; display:none; }
.status.active { display:block; }
.progress-wrap { background:#1a1a1a; border-radius:8px; overflow:hidden; height:10px; margin:16px 0; }
.progress-bar { height:100%; background:linear-gradient(90deg,#ff0050,#ff2d78); border-radius:8px; transition:width .3s; width:0%; }
.stats { display:grid; grid-template-columns:1fr 1fr 1fr; gap:12px; margin-top:16px; }
.stat { background:#1a1a1a; border-radius:10px; padding:14px; text-align:center; }
.stat-val { font-size:22px; font-weight:700; color:#fff; }
.stat-label { font-size:11px; color:#666; margin-top:4px; text-transform:uppercase; letter-spacing:.5px; }
.done-msg { text-align:center; margin-top:20px; color:#25d366; font-weight:600; font-size:15px; display:none; }
.cancel-btn { margin-top:14px; width:100%; padding:10px; background:transparent; border:1px solid #333; border-radius:10px; color:#888; font-size:13px; cursor:pointer; }
.cancel-btn:hover { border-color:#ff0050; color:#ff0050; }
.footer { text-align:center; margin-top:28px; font-size:11px; color:#444; }
</style>
</head>
<body>
<div class="container">
  <h1>TikTok View Bot</h1>
  <p class="sub">Send 1000 views to any TikTok video — runs on cloud, not your PC.</p>
  <div class="input-group">
    <label>TikTok Video URL</label>
    <input type="text" id="urlInput" placeholder="https://www.tiktok.com/@user/video/123..." />
  </div>
  <button class="btn" id="startBtn" onclick="startBot()">Start View Bot</button>
  <div class="status" id="statusPanel">
    <div class="progress-wrap"><div class="progress-bar" id="progressBar"></div></div>
    <div class="stats">
      <div class="stat"><div class="stat-val" id="completedVal">0</div><div class="stat-label">Completed</div></div>
      <div class="stat"><div class="stat-val" id="failedVal">0</div><div class="stat-label">Failed</div></div>
      <div class="stat"><div class="stat-val" id="totalVal">0</div><div class="stat-label">Total</div></div>
    </div>
    <div class="done-msg" id="doneMsg">All views sent!</div>
    <button class="cancel-btn" onclick="cancelJob()">Cancel</button>
  </div>
  <p class="footer">Cloud-based &middot; No downloads &middot; Free tier</p>
</div>
<script>
let jobId = null;
let pollInterval = null;

async function startBot() {
  const url = document.getElementById('urlInput').value.trim();
  if (!url || !url.includes('tiktok.com')) {
    alert('Enter a valid TikTok URL');
    return;
  }
  const btn = document.getElementById('startBtn');
  btn.disabled = true;
  btn.textContent = 'Starting...';
  try {
    const res = await fetch('/api/start', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({url})
    });
    const data = await res.json();
    if (data.error) { alert(data.error); btn.disabled=false; btn.textContent='Start View Bot'; return; }
    jobId = data.job_id;
    document.getElementById('statusPanel').classList.add('active');
    btn.textContent = 'Running...';
    pollInterval = setInterval(pollStatus, 1500);
  } catch(e) {
    alert('Error starting bot');
    btn.disabled=false; btn.textContent='Start View Bot';
  }
}

async function pollStatus() {
  if (!jobId) return;
  try {
    const res = await fetch('/api/status/' + jobId);
    const d = await res.json();
    const pct = d.target > 0 ? ((d.completed + d.failed) / d.target * 100) : 0;
    document.getElementById('progressBar').style.width = Math.min(pct,100) + '%';
    document.getElementById('completedVal').textContent = d.completed;
    document.getElementById('failedVal').textContent = d.failed;
    document.getElementById('totalVal').textContent = d.completed + d.failed;
    if (d.finished) {
      clearInterval(pollInterval);
      document.getElementById('doneMsg').style.display = 'block';
      document.getElementById('startBtn').textContent = 'Start View Bot';
      document.getElementById('startBtn').disabled = false;
    }
  } catch(e) {}
}

async function cancelJob() {
  if (!jobId) return;
  await fetch('/api/cancel/' + jobId, {method:'POST'});
  clearInterval(pollInterval);
  jobId = null;
  document.getElementById('startBtn').textContent = 'Start View Bot';
  document.getElementById('startBtn').disabled = false;
  document.getElementById('statusPanel').classList.remove('active');
  document.getElementById('progressBar').style.width = '0%';
}
</script>
</body>
</html>"""


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(__import__("os").environ.get("PORT", 5000)))
