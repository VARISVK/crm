# crm

A small CRM for visa expiry reminders. Keep a list of customers (typed in or imported from
Excel) and send each one a WhatsApp message, through [WAHA](https://waha.devlike.pro), on the day
their visa expires (UAE time).

Flask, SQLite, gunicorn.

## Setup

Needs Python 3.10+ on Linux or macOS, and Docker for WAHA.

```bash
python3 -m venv venv
. venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # then fill it in
set -a; . ./.env; set +a  # the app reads environment variables, not the file
python3 init_db.py
docker compose up -d      # starts WAHA on 127.0.0.1:3000
```

Open WAHA at <http://localhost:3000> and link your WhatsApp account by scanning the QR code.

## Environment variables

| Name | Default | Purpose |
| --- | --- | --- |
| `APP_PASSWORD` | none | Required, 12+ characters. Without it every request is refused. |
| `APP_USERNAME` | `admin` | Login name. |
| `TRUSTED_PROXY_COUNT` | `0` | Reverse proxies in front of the app (1 on Railway or nginx). |
| `DB_PATH` | `./crm.db` | SQLite database file. |
| `WAHA_URL` | `http://localhost:3000` | WAHA address. |
| `WAHA_API_KEY` | none | Same key WAHA is started with. Required by `docker compose`. |
| `WAHA_SESSION` | `default` | WAHA session name. |
| `FLASK_DEBUG` | `False` | Development server only; binds to localhost when on. |
| `PORT` | `8080` | Development server only. |

## Run

```bash
python3 app.py                                                  # development
gunicorn app:app --bind 0.0.0.0:8080 --timeout 330              # production
python3 send_notifications.py                                   # send today's reminders now
```

The browser asks for the username and password. Serve the app over HTTPS, because the login is
sent with every request.

The Excel import needs these columns: `Customer Name`, `Visa Type`, `Visa expiry date`, `CC`,
`phone`.

## Scheduling reminders

Run `send_notifications.py` once a day at 03:00 UTC (07:00 UAE). A second run on the same day
skips messages that were already sent.

- **Own server:** see [`crm-cron`](crm-cron).
- **External scheduler** (for hosts without cron): send a `POST` to
  `/api/trigger-notifications` using the login as HTTP Basic auth.

A run started over HTTP is limited to 5 minutes, roughly 40 messages. Use cron for larger lists.

## Deploying

- **Railway:** [`railway.json`](railway.json) holds the build and start commands. Set the
  variables above, and put the database on a volume (`DB_PATH`), or it is lost on each deploy.
  [`Dockerfile.waha`](Dockerfile.waha) runs WAHA; give it `WAHA_API_KEY` too.
- **Linux server:** copy the project to `/home/ubuntu/crm-app`, create `.env` (`chmod 600`), then
  install [`crm-app.service`](crm-app.service) under systemd.

## Test

```bash
pip install -r requirements-dev.txt
pytest
ruff check . && ruff format --check .
```

## Known limits

- The **Edit** button does not update a record: there is no update endpoint, so saving adds a new
  one. Delete the old record afterwards.
- Login throttling is counted per gunicorn worker and resets on restart.
