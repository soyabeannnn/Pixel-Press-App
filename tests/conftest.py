import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ.update(BUCKET="test-bucket", INSTANCE_ID="i-test", AWS_ACCESS_KEY_ID="fake",
                  AWS_SECRET_ACCESS_KEY="fake")
# Set TEST_DATABASE_URL to run the same tests against a real, empty MySQL database.
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "sqlite://")

import boto3  # noqa: E402
from moto import mock_aws  # noqa: E402

mock = mock_aws()   # must be active before config.py reads Parameter Store
mock.start()
s3 = boto3.client("s3", region_name="us-east-1")
s3.create_bucket(Bucket="test-bucket")
boto3.client("ssm", region_name="us-east-1").put_parameter(
    Name="/pixelpress/secret_key", Value="test", Type="SecureString")

import app as application  # noqa: E402
import models  # noqa: E402


@pytest.fixture(autouse=True)
def clean():
    models.Base.metadata.drop_all(models.engine)
    models.Base.metadata.create_all(models.engine)
    for item in s3.list_objects_v2(Bucket="test-bucket").get("Contents", []):
        s3.delete_object(Bucket="test-bucket", Key=item["Key"])
    application.limiter.reset()


@pytest.fixture
def new_client():
    def make(email=None):
        client = application.app.test_client()
        if email:
            reply = client.post("/register", data={"email": email, "password": "password1"})
            assert reply.status_code == 303
        return client
    return make


@pytest.fixture
def stored():
    return lambda: sorted(item["Key"] for item in
                          s3.list_objects_v2(Bucket="test-bucket").get("Contents", []))
