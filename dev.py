"""Run PixelPress on a laptop with no AWS account: python dev.py

S3 and Parameter Store are imitated by moto, and SQLite stands in for MySQL.
Everything is thrown away when the program stops.
"""
import os
import tempfile

from moto.server import ThreadedMotoServer

fake_aws = ThreadedMotoServer(ip_address="127.0.0.1", port=5001)
fake_aws.start()
folder = tempfile.TemporaryDirectory(prefix="pixelpress-", ignore_cleanup_errors=True)
os.environ.update(
    AWS_ENDPOINT_URL="http://127.0.0.1:5001", AWS_ACCESS_KEY_ID="fake",
    AWS_SECRET_ACCESS_KEY="fake", BUCKET="pixelpress-local", INSTANCE_ID="laptop",
    DATABASE_URL="sqlite:///" + os.path.join(folder.name, "dev.db").replace("\\", "/"),
)
os.environ.pop("AWS_PROFILE", None)
os.environ.pop("AWS_SESSION_TOKEN", None)

import boto3  # noqa: E402  (must come after the settings above)

boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="pixelpress-local")
boto3.client("ssm", region_name="us-east-1").put_parameter(
    Name="/pixelpress/secret_key", Value="laptop-only", Type="SecureString")

import bcrypt  # noqa: E402

from app import app  # noqa: E402
from models import Base, Session, User, engine  # noqa: E402

Base.metadata.create_all(engine)
with Session.begin() as db:
    db.add(User(email="admin@example.com", role="admin",
                password_hash=bcrypt.hashpw(b"password", bcrypt.gensalt()).decode()))
print("\nOpen http://127.0.0.1:8080 and log in as admin@example.com / password\n")
app.run(host="127.0.0.1", port=8080, threaded=True)
