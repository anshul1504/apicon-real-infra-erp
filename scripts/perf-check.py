"""NFR-01 read-latency check: N concurrent signed-in users hit indexed interactive list / detail reads; prints p50 / p95 / max per
endpoint and overall against the p95 < 750 ms target. Writes are measured separately (create MR draft → p95 < 2 s target).
Usage: python3 scripts/perf-check.py [--users 100] [--rounds 5] [--base http://localhost:8000]
Run against a production-like server (gunicorn / uvicorn workers), not `runserver`, for acceptance numbers."""
import argparse, json, statistics, subprocess, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ap = argparse.ArgumentParser(); ap.add_argument('--users', type=int, default=100); ap.add_argument('--rounds', type=int, default=5)
ap.add_argument('--base', default='http://localhost:8000'); ap.add_argument('--think', type=float, default=0, help='seconds a user pauses between clicks (realistic: 2–5)')
a = ap.parse_args()
code = ("import json;from iam.models import User;from rest_framework_simplejwt.tokens import RefreshToken;from core.models import Project\n"
        "out={}\nfor n in ['pm.sky','eng.sky','buyer','accountant','hr.admin','store.sky','qa.sky','billing.sky']:\n"
        " u=User.objects.filter(username=n).first()\n if u:\n  r=RefreshToken.for_user(u);r['sv']=u.security_version;out[n]=str(r.access_token)\n"
        "print(json.dumps({'tokens':out,'project':str(Project.objects.get(code='SKY').pk)}))")
import os, shutil
if shutil.which('docker'):
    d = json.loads(subprocess.check_output(['docker', 'compose', 'exec', '-T', 'backend', 'python', 'manage.py', 'shell', '-c', code], cwd=ROOT).decode().strip().splitlines()[-1])
else:  # inside the backend container (e.g. against gunicorn on another port)
    d = json.loads(subprocess.check_output(['python', 'manage.py', 'shell', '-c', code], cwd=os.environ.get('APP_DIR', '/app')).decode().strip().splitlines()[-1])
P = d['project']
READS = [('pm.sky', '/api/v1/me/approvals'), ('eng.sky', f'/api/v1/material-requests?project={P}'), ('buyer', '/api/v1/purchase-orders'),
         ('buyer', '/api/v1/vendors'), ('qa.sky', '/api/v1/quality-snags'), ('billing.sky', '/api/v1/ra-bills'), ('accountant', '/api/v1/journals'),
         ('hr.admin', '/api/v1/employees'), ('store.sky', '/api/v1/goods-receipts'), ('pm.sky', '/api/v1/work-orders'), ('pm.sky', '/api/v1/me/profile')]
READS = [(u, p) for u, p in READS if u in d['tokens']]


def hit(job):
    user, path = job
    req = urllib.request.Request(a.base + path, headers={'Authorization': 'Bearer ' + d['tokens'][user]})
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=30) as r: r.read(); st = r.status
    except urllib.error.HTTPError as e: st = e.code
    except Exception: st = 0
    return path, st, (time.perf_counter() - t) * 1000


import random
def user(i):
    out = []
    time.sleep(random.uniform(0, a.think))  # users arrive spread out, like a working day
    for k in range(a.rounds):
        out.append(hit(READS[(i + k) % len(READS)]))
        if a.think: time.sleep(random.uniform(a.think * .5, a.think * 1.5))
    return out
for j in READS: hit(j)  # warm-up
t0 = time.time()
with ThreadPoolExecutor(a.users) as ex: res = [r for rows in ex.map(user, range(a.users)) for r in rows]
wall = time.time() - t0
p95 = lambda xs: sorted(xs)[max(0, int(len(xs) * .95) - 1)]
by = {}
for path, st, ms in res: by.setdefault(path, []).append((st, ms))
print(f'{a.users} concurrent users · think {a.think}s · {len(res)} reads · {len(res) / wall:.0f} req/s')
for path, rows in by.items():
    ms = [m for _, m in rows]; errs = sum(1 for s, _ in rows if s >= 400 or s == 0)
    print(f'  {path[:60]:60} p50 {statistics.median(ms):6.0f} ms  p95 {p95(ms):6.0f} ms  max {max(ms):6.0f}  errors {errs}')
allms = [m for _, _, m in res]; errors = sum(1 for _, s, _ in res if s >= 400 or s == 0)
print(f'OVERALL p95 {p95(allms):.0f} ms (target < 750) · errors {errors}')
