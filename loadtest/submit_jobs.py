"""Tests T4, T6 and T8: submit jobs one after another and record every result.

    python loadtest/submit_jobs.py --url http://ALB-ADDRESS --count 50                    (T4, T6)
    python loadtest/submit_jobs.py --url http://ALB-ADDRESS --count 20 --file photo.jpg   (T8, a 2 MB image)

Set PIXELPRESS_EMAIL and PIXELPRESS_PASSWORD to a registered test account first.
"""
import argparse
import collections
import csv
import io
import os
import time
from datetime import datetime, timezone

import requests
from PIL import Image

parser = argparse.ArgumentParser()
parser.add_argument("--url", required=True)
parser.add_argument("--count", type=int, default=50)
parser.add_argument("--file", help="image to send; a small one is generated if omitted")
parser.add_argument("--width", type=int, default=1080)
parser.add_argument("--csv", default="results.csv")
args = parser.parse_args()
base = args.url.rstrip("/")

if args.file:
    with open(args.file, "rb") as handle:
        picture = handle.read()
else:
    buffer = io.BytesIO()
    Image.linear_gradient("L").resize((1600, 1200)).convert("RGB").save(buffer, "PNG")
    picture = buffer.getvalue()

client = requests.Session()
login = client.post(base + "/login", timeout=30, allow_redirects=False, data={
    "email": os.environ["PIXELPRESS_EMAIL"], "password": os.environ["PIXELPRESS_PASSWORD"]})
if login.status_code != 303:
    raise SystemExit(f"Login failed with HTTP {login.status_code}")

rows = []
for number in range(1, args.count + 1):
    sent_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    started = time.perf_counter()
    try:
        reply = client.post(base + "/images", timeout=60, allow_redirects=False,
                            files={"image": ("test.png", picture)}, data={"width": args.width})
        result = reply.headers.get("X-Job-Status", f"HTTP {reply.status_code}")
        instance = reply.headers.get("X-Instance-ID", "none")
    except requests.RequestException as error:
        result, instance = type(error).__name__, "none"
    seconds = round(time.perf_counter() - started, 2)
    rows.append((number, sent_at, seconds, result, instance))
    print(f"{number:3}  {sent_at} UTC  {seconds:6.2f} s  {result:8}  {instance}", flush=True)

with open(args.csv, "w", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow(["number", "sent_at_utc", "seconds", "result", "instance"])
    writer.writerows(rows)

done = sum(row[3] == "done" for row in rows)
fast = sum(row[3] == "done" and row[2] <= 5 for row in rows)
print(f"\n{done} of {len(rows)} jobs done, {len(rows) - done} failed")
print(f"{fast} of {len(rows)} finished within 5 seconds, including the upload")
print("Jobs per server:", dict(collections.Counter(row[4] for row in rows)))
print("Saved to", args.csv)
