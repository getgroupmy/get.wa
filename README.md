# GET.WA

Self-hosted Android operator queue for WhatsApp Business. Pilot only. One trusted application and multiple phones sharing its queue. Separate database and keys from GET.SMS.

## Run on the Mac mini

Use Python 3.12. Generate keys once and keep them in a secret manager. Restore the same values on restart. PHONE_KEYS accepts comma-separated unique keys, one per phone. Keep DATA_KEY private and backed up.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python test_gateway.py
export APP_KEY=$(openssl rand -hex 32)
export PHONE_KEYS=$(openssl rand -hex 32)
export DATA_KEY=$(python -c 'from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())')
umask 077
uvicorn gateway:app --host 127.0.0.1 --port 8765
```

Port 8765 is an example. Set DB to a persistent local SQLite path (default wa.db). Put a private HTTPS reverse proxy in front of localhost for phone access. Disable request body and credential logging. Keep the pilot off the public internet.

## Trial

Use your own consenting test number. From another shell with APP_KEY available:

```sh
curl http://127.0.0.1:8765/v1/messages -H "X-API-Key: $APP_KEY" -H 'Content-Type: application/json' \
  -d '{"to":"+60123456789","body":"Your driver has arrived.","external_ref":"ride-1042-arrival"}'
curl http://127.0.0.1:8765/v1/messages/MESSAGE_ID -H "X-API-Key: $APP_KEY"
```

Open the private HTTPS root in Chrome on Android with WhatsApp Business signed in. Enter the individual device key, claim, open the draft, verify the business account, recipient and text, then tap Send. Return to record the result. Validate this intent on your phone before rollout, including with both WhatsApp apps installed. If the draft fails to open, check chat history and record skipped or uncertain as appropriate.

## Contract and limits

- GET.SMS-style request subset. Use transactional or support, 1–1000 characters, ttl_minutes 1–1440 (default 30). Use unique opaque external_ref values for retry deduplication. References remain reserved after completion. Without a reference each request creates a job.
- POST /gateway/claim with X-Device-Key returns the same active job to its phone until reported or expired. POST /gateway/report takes id and outcome. Poll GET /v1/messages/{id} with X-API-Key for queued, claimed, operator_confirmed, skipped, uncertain or expired.
- No automatic reassignment after handoff. A lost phone leaves its claim until expiry. Check chat history before resending. Expiry cannot recall an opened draft. Operator confirmation is self-reported. No provider receipts.
- Phone and body are encrypted together. Reports clear the payload and expiry clears it on the next database operation. IDs, reference, deadlines, state and hashed device identifier remain. Protect database backups and the phone, where draft data is visible.
- No native APK, inbound sync, unattended OTP, webhooks, per-client isolation, rate limits or admin console yet. Keep automated OTP on GET.SMS. No changes required to GET.RIDE for standalone testing.
