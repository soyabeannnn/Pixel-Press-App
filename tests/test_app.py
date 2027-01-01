import io
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

from PIL import Image as Pillow
from sqlalchemy import select, update

import app as application
from models import Image, Job, Session, User, utcnow


def picture(size=(1600, 800)):
    out = io.BytesIO()
    Pillow.new("RGB", size, "teal").save(out, "PNG")
    return out.getvalue()


def send(client, data=None, name="poster.png", **fields):
    return client.post("/images", data={"image": (io.BytesIO(data or picture()), name), **fields})


def rows(model):
    with Session() as db:
        return db.scalars(select(model)).all()


def test_health_does_not_touch_the_database(new_client, monkeypatch):
    def broken(*_):
        raise RuntimeError("database down")
    monkeypatch.setattr(application.engine.__class__, "connect", broken)
    assert new_client().get("/health").status_code == 200
    assert new_client().get("/ready").status_code == 503


def test_ready(new_client):
    assert new_client().get("/ready").status_code == 200


def test_account_rules(new_client):
    client = new_client("a@example.com")
    assert client.get("/images").status_code == 200
    client.post("/logout")
    assert client.get("/images").headers["Location"] == "/login"
    bad = {"email": "a@example.com", "password": "wrong-password"}
    assert client.post("/login", data=bad).status_code == 401
    assert client.post("/login", data={**bad, "password": "x" * 100}).status_code == 401
    assert client.post("/login", data={"email": "A@Example.com", "password": "password1"}).status_code == 303
    again = {"email": "a@example.com", "password": "password1"}
    assert b"already registered" in client.post("/register", data=again).data
    assert client.post("/register", data={"email": "b@example.com", "password": "short"}).status_code == 400
    assert client.post("/register", data={"email": "b@example.com", "password": "x" * 73}).status_code == 400
    assert rows(User)[0].password_hash.startswith("$2b$")


def test_login_limit_is_per_forwarded_address(new_client):
    client, body = new_client(), {"email": "x@example.com", "password": "nope"}
    first = {"X-Forwarded-For": "203.0.113.1"}
    codes = [client.post("/login", data=body, headers=first).status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]
    assert client.post("/login", data=body, headers={"X-Forwarded-For": "203.0.113.2"}).status_code == 401


def test_upload_download_delete(new_client, stored):
    client = new_client("a@example.com")
    reply = send(client, width="1080", format="JPEG", quality="70", watermark="Club")
    assert (reply.status_code, reply.headers["X-Job-Status"]) == (303, "done")
    image, job = rows(Image)[0], rows(Job)[0]
    assert (image.width, image.height, image.format) == (1600, 800, "PNG")
    assert (job.status, job.instance_id) == ("done", "i-test")
    assert job.operations == {"width": 1080, "quality": 70, "watermark": "Club", "fmt": "JPEG"}
    assert job.processing_ms is not None and job.output_size_bytes > 0
    assert stored() == [image.original_key, f"processed/{image.user_id}/{job.id}.jpg"]
    assert b"poster.png" in client.get("/images").data

    link = client.get(f"/images/{image.id}/download").headers["Location"]
    query = parse_qs(urlparse(link).query)
    assert query["X-Amz-Expires"] == ["900"]
    assert "poster-pixelpress.jpg" in query["response-content-disposition"][0]

    assert client.post(f"/images/{image.id}/delete").status_code == 303
    assert stored() == [] and rows(Image) == [] and rows(Job) == []


def test_users_cannot_reach_each_others_images(new_client):
    send(new_client("owner@example.com"))
    other, image_id = new_client("other@example.com"), rows(Image)[0].id
    assert other.get(f"/images/{image_id}/download").status_code == 404
    assert other.post(f"/images/{image_id}/delete").status_code == 404
    assert b"poster.png" not in other.get("/images").data
    assert new_client().post(f"/images/{image_id}/delete").headers["Location"] == "/login"
    assert len(rows(Image)) == 1


def test_bad_uploads_store_nothing(new_client, stored):
    client = new_client("a@example.com")
    assert b"Only JPEG" in send(client, b"plain text", "fake.png").data
    assert send(client, width="abc").status_code == 400
    assert send(client, width="999999").status_code == 400
    assert send(client, quality="0").status_code == 400
    assert send(client, format="GIF").status_code == 400
    assert send(client, watermark="x" * 61).status_code == 400
    assert client.post("/images").status_code == 400
    assert send(client, b"x" * (10 * 1024 * 1024 + 1)).status_code == 400
    assert send(client, b"x" * (11 * 1024 * 1024)).status_code == 413
    assert stored() == [] and rows(Image) == []


def test_damaged_image_is_recorded_as_failed(new_client, stored):
    out = io.BytesIO()
    Pillow.effect_noise((800, 800), 80).save(out, "PNG")
    client = new_client("a@example.com")
    assert send(client, out.getvalue()[:20000]).headers["X-Job-Status"] == "failed"
    job = rows(Job)[0]
    assert job.status == "failed" and "damaged" in job.error_message
    assert b"damaged" in client.get("/images").data
    assert client.get(f"/images/{job.image_id}/download").status_code == 404
    assert client.post(f"/images/{job.image_id}/delete").status_code == 303 and stored() == []


def test_database_failure_removes_the_original(new_client, stored, monkeypatch):
    client = new_client("a@example.com")
    monkeypatch.setattr(application, "Image", lambda **_: 1 / 0)
    assert send(client).status_code == 500
    assert stored() == []


def test_interrupted_job_is_explained(new_client):
    client = new_client("a@example.com")
    send(client)
    with Session.begin() as db:
        db.execute(update(Job).values(status="processing", created_at=utcnow() - timedelta(minutes=6)))
    assert b"Interrupted" in client.get("/images").data


def test_admin_page_needs_the_role(new_client):
    client = new_client("a@example.com")
    send(client)
    assert client.get("/admin").status_code == 403
    with Session.begin() as db:
        db.execute(update(User).values(role="admin"))
    page = client.get("/admin")
    assert page.status_code == 200 and b"i-test" in page.data


def test_pages_and_escaping(new_client):
    client = new_client("a@example.com")
    for number in range(21):
        send(client, picture((20, 20)), name=f"<b>{number}.png")
    first, second = client.get("/images").data, client.get("/images?page=2").data
    assert b"Older" in first and b"&lt;b&gt;20.png" in first and b"<b>20" not in first
    assert b"&lt;b&gt;0.png" in second and b"Newer" in second
