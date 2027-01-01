"""PixelPress web application (routes from Table 8 of the architecture document)."""
import logging
import re
import threading
import time
import uuid
from functools import wraps

import bcrypt
import boto3
from botocore.config import Config
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload, selectinload
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.utils import secure_filename

import config
from imaging import FORMATS, open_checked, process
from models import Image, Job, Session, User, engine

MAX_UPLOAD = 10 * 1024 * 1024
LINK_SECONDS = 900
PAGE_SIZE = 20
CONTENT_TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("pixelpress")

app = Flask(__name__)
app.config.update(
    SECRET_KEY=config.SECRET_KEY,
    MAX_CONTENT_LENGTH=MAX_UPLOAD + 512 * 1024,   # room for the other form fields
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",                # blocks cross-site form posts
    # SESSION_COOKIE_SECURE stays off: the demo is plain HTTP, so login would fail.
)
# One proxy (the load balancer) sits in front, so trust exactly one forwarded address.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)
# Counted in memory, so separately in each Gunicorn worker on each server.
limiter = Limiter(get_remote_address, app=app, storage_uri="memory://")

s3 = boto3.client("s3", region_name=config.REGION, config=Config(signature_version="s3v4"))

# One image at a time per worker keeps a t3.micro within its 1 GiB of memory, while
# the other threads keep answering /health.
processing_lock = threading.Lock()

# Checked when an email is unknown, so both kinds of failed login take the same time.
DUMMY_HASH = bcrypt.hashpw(b"unused", bcrypt.gensalt())


# --- Helpers ---------------------------------------------------------------

def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        with Session() as db:
            g.user = db.get(User, session["user_id"]) if "user_id" in session else None
        if g.user is None:
            session.clear()
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapper


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapper(*args, **kwargs):
        if g.user.role != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapper


def owned_image(db, image_id):
    """Find an image by id AND owner, so changing the number in the URL gives a 404."""
    image = db.scalar(select(Image).options(selectinload(Image.jobs))
                      .where(Image.id == image_id, Image.user_id == g.user.id))
    return image or abort(404)


def read_operations(form):
    """Turn the form into process() arguments, or raise ValueError with a readable message."""
    def number(name, low, high, default):
        raw = form.get(name, "").strip()
        if not raw:
            return default
        if not re.fullmatch(r"[0-9]{1,5}", raw) or not low <= int(raw) <= high:
            raise ValueError(f"{name.capitalize()} must be a whole number from {low} to {high}")
        return int(raw)

    fmt = form.get("format", "") or None
    if fmt is not None and fmt not in FORMATS:
        raise ValueError("Choose JPEG, PNG or WebP as the output format")
    watermark = form.get("watermark", "").strip() or None
    if watermark and len(watermark) > 60:
        raise ValueError("The watermark can be at most 60 characters")
    return {"width": number("width", 16, 6000, None), "quality": number("quality", 1, 95, 80),
            "watermark": watermark, "fmt": fmt}


def delete_objects(keys):
    result = s3.delete_objects(Bucket=config.BUCKET,
                               Delete={"Objects": [{"Key": key} for key in keys], "Quiet": True})
    if result.get("Errors"):
        raise RuntimeError(f"S3 could not delete: {result['Errors']}")


@app.template_filter("filesize")
def filesize(size):
    if size is None:
        return ""
    return f"{size / 1024:.0f} KB" if size < 1024 * 1024 else f"{size / 1024 / 1024:.1f} MB"


@app.context_processor
def template_globals():
    return {"instance_id": config.INSTANCE_ID, "user": g.get("user"), "max_upload": MAX_UPLOAD}


@app.after_request
def add_headers(response):
    response.headers["X-Instance-ID"] = config.INSTANCE_ID   # evidence for test T4
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


# --- Health ----------------------------------------------------------------

@app.get("/health")
def health():
    return "ok"


@app.get("/ready")
def ready():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:
        log.exception("readiness check failed")
        return "database unavailable", 503
    return "ready"


# --- Accounts --------------------------------------------------------------

@app.get("/")
def index():
    return redirect(url_for("images" if "user_id" in session else "login"))


@app.route("/register", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def register():
    if request.method == "GET":
        return render_template("account.html", mode="register")
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    error = None
    if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        error = "Enter a valid email address"
    elif len(password) < 8:
        error = "Use a password of at least 8 characters"
    elif len(password.encode()) > 72:             # bcrypt cannot hash more than this
        error = "Use a shorter password (72 characters at most)"
    else:
        hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
        try:
            with Session.begin() as db:
                new_user = User(email=email, password_hash=hashed)
                db.add(new_user)
        except IntegrityError:
            error = "That email is already registered"
    if error:
        flash(error, "error")
        return render_template("account.html", mode="register", email=email), 400
    session.clear()
    session["user_id"] = new_user.id
    return redirect(url_for("images"), 303)


@app.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def login():
    if request.method == "GET":
        return render_template("account.html", mode="login")
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "").encode()[:72]
    with Session() as db:
        found = db.scalar(select(User).where(User.email == email))
    matches = bcrypt.checkpw(password, found.password_hash.encode() if found else DUMMY_HASH)
    if not (found and matches):
        flash("Email or password is incorrect", "error")
        return render_template("account.html", mode="login", email=email), 401
    session.clear()
    session["user_id"] = found.id
    return redirect(url_for("images"), 303)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"), 303)


# --- Images ----------------------------------------------------------------

def render_images(status=200):
    page = max(1, request.args.get("page", 1, type=int))
    with Session() as db:
        rows = db.scalars(select(Image).options(selectinload(Image.jobs))
                          .where(Image.user_id == g.user.id).order_by(Image.id.desc())
                          .offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE + 1)).all()
    return render_template("images.html", images=rows[:PAGE_SIZE], page=page,
                           has_next=len(rows) > PAGE_SIZE, form=request.form), status


@app.get("/images")
@login_required
def images():
    return render_images()


@app.post("/images")
@login_required
def upload():
    # 1-2. Read and validate before anything is stored.
    try:
        file = request.files.get("image")
        if file is None or not file.filename:
            raise ValueError("Choose an image to upload")
        data = file.read()
        if len(data) > MAX_UPLOAD:
            raise ValueError("The image is larger than 10 MB")
        operations = read_operations(request.form)
        img, source_format = open_checked(data)
    except ValueError as exc:
        flash(str(exc), "error")
        return render_images(400)

    # 3. Save the original.
    extension = FORMATS[source_format]
    original_key = f"originals/{g.user.id}/{uuid.uuid4()}.{extension}"
    s3.put_object(Bucket=config.BUCKET, Key=original_key, Body=data,
                  ContentType=CONTENT_TYPES[extension])

    # 4. Record it. If that fails, do not leave an orphaned file behind.
    try:
        with Session.begin() as db:
            image = Image(user_id=g.user.id, original_key=original_key,
                          original_name=file.filename[-255:], format=source_format,
                          size_bytes=len(data), width=img.width, height=img.height)
            job = Job(image=image, operations=operations, instance_id=config.INSTANCE_ID)
            db.add_all([image, job])
    except Exception:
        delete_objects([original_key])
        raise

    status = run_job(job.id, g.user.id, data, operations)
    if status == "done":
        flash("Your image is ready to download", "success")
    else:
        flash("The image could not be processed. See the reason below, then try again.", "error")
    response = redirect(url_for("images"), 303)
    response.headers["X-Job-Status"] = status     # read by the load test scripts
    return response


def run_job(job_id, user_id, data, operations):
    """Steps 5-7: process, save the result and record the outcome."""
    changes = {}
    try:
        with processing_lock:
            started = time.perf_counter()
            output, extension = process(data, **operations)
            changes["processing_ms"] = round((time.perf_counter() - started) * 1000)
        output_key = f"processed/{user_id}/{job_id}.{extension}"
        s3.put_object(Bucket=config.BUCKET, Key=output_key, Body=output,
                      ContentType=CONTENT_TYPES[extension])
        changes.update(status="done", output_key=output_key, output_size_bytes=len(output))
    except Exception as exc:
        log.exception("job id=%s failed", job_id)
        damaged = isinstance(exc, (OSError, SyntaxError, ValueError))
        message = "The file is damaged or incomplete" if damaged else "Processing error"
        changes.update(status="failed", error_message=f"{message} ({exc})"[:500])

    with Session.begin() as db:
        job = db.get(Job, job_id)
        if job:
            for name, value in changes.items():
                setattr(job, name, value)
    if job is None and "output_key" in changes:   # deleted while it was processing
        delete_objects([changes["output_key"]])
    log.info("job id=%s user=%s status=%s ms=%s bytes=%s instance=%s", job_id, user_id,
             changes["status"], changes.get("processing_ms"), changes.get("output_size_bytes"),
             config.INSTANCE_ID)
    return changes["status"]


@app.get("/images/<int:image_id>/download")
@login_required
def download(image_id):
    with Session() as db:
        image = owned_image(db, image_id)
    job = next((job for job in image.jobs if job.status == "done"), None) or abort(404)
    stem = secure_filename(image.original_name.rsplit(".", 1)[0]) or f"image-{image.id}"
    name = f"{stem}-pixelpress.{job.output_key.rsplit('.', 1)[1]}"
    link = s3.generate_presigned_url("get_object", ExpiresIn=LINK_SECONDS, Params={
        "Bucket": config.BUCKET, "Key": job.output_key,
        "ResponseContentDisposition": f'attachment; filename="{name}"'})
    return redirect(link)


@app.post("/images/<int:image_id>/delete")
@login_required
def delete(image_id):
    with Session.begin() as db:
        image = owned_image(db, image_id)
        # Files first: if S3 fails, the row survives and the user can try again.
        delete_objects([image.original_key] + [j.output_key for j in image.jobs if j.output_key])
        db.delete(image)
    flash("Image deleted", "success")
    return redirect(url_for("images"), 303)


# --- Admin -----------------------------------------------------------------

@app.get("/admin")
@admin_required
def admin():
    with Session() as db:
        users = db.execute(
            select(User, func.count(Image.id)).outerjoin(Image, Image.user_id == User.id)
            .group_by(User.id).order_by(User.id)).all()
        jobs = db.scalars(select(Job).options(joinedload(Job.image).joinedload(Image.user))
                          .order_by(Job.id.desc()).limit(100)).all()
        per_instance = db.execute(select(Job.instance_id, func.count()).group_by(Job.instance_id)
                                  .order_by(func.count().desc())).all()
        storage = ((db.scalar(select(func.sum(Image.size_bytes))) or 0)
                   + (db.scalar(select(func.sum(Job.output_size_bytes))) or 0))
    return render_template("admin.html", users=users, jobs=jobs, per_instance=per_instance,
                           total_jobs=sum(count for _, count in per_instance),
                           storage=int(storage))


# --- Errors ----------------------------------------------------------------

@app.errorhandler(HTTPException)
def http_error(error):
    messages = {403: "Only administrators can open this page.",
                404: "This page or image does not exist.",
                413: "The image is larger than 10 MB.",
                429: "Too many attempts. Wait a minute, then try again."}
    message = messages.get(error.code, "Something went wrong. Please try again.")
    return render_template("error.html", message=message), error.code
