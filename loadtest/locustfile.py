"""Test T5: keep submitting large images so CPU rises and Auto Scaling adds a server.

    locust -f loadtest/locustfile.py --host http://ALB-ADDRESS --users 10 --spawn-rate 1 \
           --run-time 10m --headless

Set PIXELPRESS_EMAIL and PIXELPRESS_PASSWORD to a registered test account first.
"""
import io
import os

import requests
from locust import HttpUser, between, events, task
from PIL import Image

cookies = {}


def large_image():
    """20 megapixels but a small file: heavy for the server's CPU, light on your upload speed."""
    ramp = Image.linear_gradient("L").resize((5000, 4000))
    img = Image.merge("RGB", (ramp, ramp.transpose(Image.Transpose.ROTATE_180), ramp))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


PICTURE = large_image()


@events.test_start.add_listener
def log_in_once(environment, **_):
    """All simulated users share one login, so the login limit is never reached."""
    reply = requests.post(environment.host.rstrip("/") + "/login", timeout=30, allow_redirects=False, data={
        "email": os.environ["PIXELPRESS_EMAIL"], "password": os.environ["PIXELPRESS_PASSWORD"]})
    if reply.status_code != 303:
        raise SystemExit(f"Login failed with HTTP {reply.status_code}")
    cookies.update(reply.cookies.get_dict())


class Uploader(HttpUser):
    wait_time = between(0.5, 1.5)

    def on_start(self):
        self.client.cookies.update(cookies)

    @task
    def submit(self):
        with self.client.post("/images", files={"image": ("load.png", PICTURE)},
                              data={"format": "WEBP", "quality": "80", "watermark": "load test"},
                              allow_redirects=False, catch_response=True) as reply:
            if reply.headers.get("X-Job-Status") != "done":
                reply.failure(f"HTTP {reply.status_code}, job not done")
