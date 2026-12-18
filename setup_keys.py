import base64
import os
import secrets

with open('.env','x',opener=lambda path,flags: os.open(path,flags,0o600)) as f:
    for name in ('MANAGER_KEY','APP_KEY','PHONE_KEYS','ADMIN_KEY'):
        print(name+'='+secrets.token_hex(32),file=f)
    print('DATA_KEY='+base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),file=f)
