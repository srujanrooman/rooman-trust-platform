# Rooman Mail — Internal SMTP Relay Setup

Rooman Trust sends authentication, contract, approval, and Rooman Sign OTP emails through Rooman's existing SMTP server via `SmtpMailer` (`backend/src/trust/platform/identity/mailer.py`).

## Required Values from Rooman IT
| Setting | Env Variable | Example / Notes |
|---|---|---|
| SMTP Host | `TRUST_SMTP_HOST` | Internal relay hostname (e.g. `smtp.internal.rooman`) |
| SMTP Port | `TRUST_SMTP_PORT` | `587` (STARTTLS) or `465` (implicit TLS/SSL) |
| Transport Security | `TRUST_SMTP_USE_TLS` / `TRUST_SMTP_USE_SSL` | `true`/`false` for port 587 STARTTLS; `false`/`true` for port 465 `SMTP_SSL` |
| Relay Credentials | `TRUST_SMTP_USERNAME`, `TRUST_SMTP_PASSWORD` | Service account credentials (injected at deploy time; never committed) |
| Sender Identity | `TRUST_SMTP_FROM_ADDRESS` | Verified sender address (e.g. `no-reply@rooman.net`) |
| Retry Budget | `TRUST_SMTP_MAX_RETRIES` | Default `2` (retries transient `4xx`/network errors; permanent `5xx` bounces fail immediately with `MailDeliveryError(permanent=True)`) |
| Mailer Backend | `TRUST_MAILER_BACKEND` | `smtp` in staging/production (`file` or `log` in local dev) |
