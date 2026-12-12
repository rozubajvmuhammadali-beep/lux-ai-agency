# Lux AI Agency

Mobile-friendly MVP for receiving document-service orders through Telegram.

## Features
- Public landing page
- Password-protected admin dashboard
- Telegram webhook order intake
- SQLite order list and basic status counts
- Health endpoint at /health

## Environment variables
- ADMIN_USER: dashboard username
- ADMIN_PASSWORD: strong dashboard password (required)
- TELEGRAM_BOT_TOKEN: bot token, stored only as a deployment secret
- TELEGRAM_WEBHOOK_SECRET: optional Telegram webhook verification secret
- DB_PATH: optional SQLite file path

## Local run
```bash
pip install -r requirements.txt
ADMIN_PASSWORD='change-this-password' uvicorn app:app --reload
```

## Deployment note
This MVP uses SQLite. On hosts with ephemeral filesystems, database contents may be lost when an instance is replaced or restarted. Configure persistent storage or migrate to managed PostgreSQL before using it for real customer records. Do not upload private customer documents or secrets to the repository.
