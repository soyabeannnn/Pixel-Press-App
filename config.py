"""Settings. Secrets come from Parameter Store at startup, never from Git."""
import os

import boto3
from sqlalchemy.engine import URL

REGION = "us-east-1"
BUCKET = os.environ["BUCKET"]
INSTANCE_ID = os.environ.get("INSTANCE_ID", "local")

ssm = boto3.client("ssm", region_name=REGION)


def param(name):
    return ssm.get_parameter(Name=f"/pixelpress/{name}", WithDecryption=True)["Parameter"]["Value"]


SECRET_KEY = param("secret_key")

if "DATABASE_URL" in os.environ:  # laptop and tests only (see dev.py)
    DB_URL = os.environ["DATABASE_URL"]
    DB_CONNECT_ARGS = {}
else:
    DB_URL = URL.create("mysql+pymysql", username=param("db_user"), password=param("db_password"),
                        host=param("db_host"), database="pixelpress")
    DB_CONNECT_ARGS = {"ssl": {"ca": "/opt/pixelpress/global-bundle.pem"}, "connect_timeout": 5}
