# PixelPress

A web app for resizing, compressing, watermarking and converting images. Flask and Pillow run on
EC2 behind a load balancer, files are stored in S3, and records are kept in RDS for MySQL.
CSC3074 Cloud Computing project.

## Run it on a laptop

No AWS account is needed. `dev.py` imitates S3 and Parameter Store, uses SQLite, and discards
everything when it stops. On Windows:

```
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
python dev.py
```

Open http://127.0.0.1:8080 and log in as `admin@example.com` / `password`.
Run the tests with `python -m pytest`.

## Files

| Path | Purpose |
| --- | --- |
| `app.py` | Routes: accounts, upload, history, download, delete, admin, health checks |
| `imaging.py` | Image validation and processing |
| `models.py` | `users`, `images` and `jobs` tables |
| `config.py` | Settings; reads secrets from Parameter Store |
| `manage.py` | Create the tables, make a user an administrator |
| `deploy/user-data.sh` | EC2 startup script |
| `loadtest/` | Scripts for tests T4, T5, T6 and T8 |

## Deploy

1. Check `VERSION`, `REPO` and `BUCKET` at the top of `deploy/user-data.sh`.
2. Push the code and a matching tag: `git tag v1.0.0`, then `git push origin main v1.0.0`.
3. Paste the whole script into the instance's User data.
4. Once, from one server, connect with Session Manager and create the tables:

```bash
cd /opt/pixelpress
set -a; . /etc/pixelpress.env; set +a
venv/bin/python manage.py create-tables
```

After registering in the browser, make yourself an administrator with
`venv/bin/python manage.py make-admin you@example.com` in the same session.

## Load tests

Register a test account, then set `PIXELPRESS_EMAIL` and `PIXELPRESS_PASSWORD`. In PowerShell:
`$env:PIXELPRESS_EMAIL = "test@example.com"`. The commands are at the top of each file in `loadtest/`.

## Known limitations

- Rate limits are counted separately in each Gunicorn worker, so the real limit is higher than 10 per minute.
- The demo uses plain HTTP, so use test accounts only.
- Each worker processes one image at a time to stay within 1 GiB of memory. Others wait their turn.
- A job interrupted by a server being terminated is shown as "Interrupted" after 5 minutes and must be uploaded again.
- Watermarks support Latin characters only.
