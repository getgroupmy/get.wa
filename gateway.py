import os, re, sqlite3, time, uuid, secrets
from contextlib import contextmanager
from typing import Literal
from cryptography.fernet import Fernet
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

app = FastAPI()
api_key = os.environ['APP_KEY']
phones = os.environ['PHONE_KEYS'].split(',')
cipher = Fernet(os.environ['DATA_KEY'])
admin = os.getenv('ADMIN_KEY')
keys = [api_key, *phones] + ([admin] if admin else [])
if len(set(keys)) != len(keys) or any(not re.fullmatch('[A-Za-z0-9_-]{32,128}', k) for k in keys):
    raise ValueError('Configure distinct random keys of at least 32 characters')

@app.middleware('http')
async def private(request, call_next):
    response = await call_next(request)
    response.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
                             'X-Frame-Options':'DENY'})
    return response

@contextmanager
def db():
    con = sqlite3.connect(os.getenv('DB','wa.db'), timeout=10)
    con.row_factory = sqlite3.Row
    try:
        with con:
            con.execute('BEGIN IMMEDIATE')
            con.execute('''CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, ref TEXT UNIQUE, payload BLOB, state TEXT,
                owner TEXT, deadline INTEGER)''')
            con.execute("CREATE TABLE IF NOT EXISTS paused(owner TEXT PRIMARY KEY)")
            con.execute("UPDATE jobs SET state='expired',payload=NULL WHERE deadline<=? AND state IN ('queued','claimed')",(int(time.time()),))
            yield con
    finally:
        con.close()

def auth(key, allowed):
    for value in allowed:
        if secrets.compare_digest(key.encode(),value.encode()):
            return
    raise HTTPException(401)

class Message(BaseModel):
    model_config = ConfigDict(extra='forbid',str_strip_whitespace=True)
    to: str = Field(max_length=32)
    body: str = Field(min_length=1,max_length=1000)
    external_ref: str | None = Field(default=None,min_length=1,max_length=120)
    ttl_minutes: int = Field(default=30,ge=1,le=1440)
    channel: Literal['transactional','support'] = 'transactional'

@app.post('/v1/messages')
def enqueue(m: Message, x_api_key: str = Header()):
    auth(x_api_key,[api_key])
    number = re.sub(r'[ ()-]','',m.to)
    if number.startswith('0'):
        number = '+60'+number[1:]
    if not re.fullmatch(r'\+[1-9][0-9]{7,14}',number):
        raise HTTPException(422,'Use an international number with + or Malaysian local format')
    m.to = number
    data = m.model_dump_json().encode()
    with db() as c:
        old = c.execute('SELECT * FROM jobs WHERE ref=?',(m.external_ref,)).fetchone()
        if old:
            if old['payload'] and cipher.decrypt(old['payload']) != data:
                raise HTTPException(409,'Reference already used')
            return dict(id=old['id'],status=old['state'])
        mid = uuid.uuid4().hex
        c.execute("INSERT INTO jobs VALUES(?,?,?,'queued',NULL,?)",
                  (mid,m.external_ref,cipher.encrypt(data),int(time.time())+60*m.ttl_minutes))
        return dict(id=mid,status='queued')

@app.get('/v1/messages/{mid}')
def status(mid: str,x_api_key: str = Header()):
    auth(x_api_key,[api_key])
    with db() as c:
        row = c.execute('SELECT id,state AS status,ref AS external_ref FROM jobs WHERE id=?',(mid,)).fetchone()
        if not row:
            raise HTTPException(404)
        return dict(row)

def device(key):
    import hashlib
    auth(key,phones)
    return hashlib.sha256(key.encode()).hexdigest()

@app.post('/gateway/claim')
def claim(x_device_key: str = Header()):
    owner = device(x_device_key)
    with db() as c:
        if c.execute("SELECT 1 FROM paused WHERE owner=?", (owner,)).fetchone():
            raise HTTPException(403, 'Device paused')
        row = c.execute("""SELECT * FROM jobs WHERE state='queued' OR
            (state='claimed' AND owner=?) ORDER BY state='claimed' DESC,rowid LIMIT 1""",(owner,)).fetchone()
        if not row:
            return None
        c.execute("UPDATE jobs SET state='claimed',owner=? WHERE id=?",(owner,row['id']))
        m = Message.model_validate_json(cipher.decrypt(row['payload']))
        return dict(id=row['id'],to=m.to,body=m.body,remaining=row['deadline']-time.time())

class Report(BaseModel):
    id: str
    outcome: Literal['operator_confirmed','skipped','uncertain']

@app.post('/gateway/report')
def report(r: Report,x_device_key: str = Header()):
    owner = device(x_device_key)
    with db() as c:
        if not c.execute("""UPDATE jobs SET state=?,payload=NULL
            WHERE id=? AND owner=? AND state IN ('claimed',?)""",(r.outcome,r.id,owner,r.outcome)).rowcount:
            raise HTTPException(409,'Expired or unavailable')
        return dict(status=r.outcome)

@app.get('/')
def home():
    return FileResponse('phone.html')

@app.get('/health')
def health():
    with db():
        return {'status':'ok'}

@app.get('/admin')
def console():
    return FileResponse('admin.html')

def authorize(key):
    if not admin:
        raise HTTPException(503,'Set ADMIN_KEY to enable the console')
    auth(key,[admin])

@app.get('/admin/overview')
def overview(x_admin_key: str = Header()):
    authorize(x_admin_key)
    with db() as c:
        paused = {r[0] for r in c.execute('SELECT owner FROM paused')}
        counts = dict(c.execute('SELECT state,count(*) FROM jobs GROUP BY state'))
        rows = c.execute('SELECT id,ref,state,deadline FROM jobs ORDER BY rowid DESC LIMIT 100')
        return dict(counts=counts, jobs=[dict(r) for r in rows],
                    phones=[dict(id=device(k)[:12],paused=device(k) in paused) for k in phones])

@app.post('/admin/phones/{identifier}/{action}')
def toggle(identifier:str, action:Literal['pause','resume'], x_admin_key:str=Header()):
    authorize(x_admin_key)
    matches = [device(k) for k in phones if device(k)[:12]==identifier]
    if len(matches)!=1:
        raise HTTPException(404)
    with db() as c:
        sql = 'INSERT OR IGNORE INTO paused VALUES(?)' if action=='pause' else 'DELETE FROM paused WHERE owner=?'
        c.execute(sql,matches)
    return {'paused':action=='pause'}

@app.post('/admin/jobs/{mid}/cancel')
def cancel(mid:str,x_admin_key:str=Header()):
    authorize(x_admin_key)
    with db() as c:
        if not c.execute("""UPDATE jobs SET state='cancelled',payload=NULL
                          WHERE id=? AND state='queued'""",(mid,)).rowcount:
            raise HTTPException(409,'Only queued messages can be cancelled')
    return {'status':'cancelled'}
