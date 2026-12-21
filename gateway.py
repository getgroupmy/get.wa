import hashlib, json, hmac
from pathlib import Path
from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import model_validator

VERSION = Path('VERSION').read_text().strip()
def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()

def initialize(c):
    if c.execute('PRAGMA user_version').fetchone()[0]:
        return
    c.execute("ALTER TABLE jobs RENAME TO legacy")
    c.execute("""CREATE TABLE jobs(id TEXT PRIMARY KEY,ref TEXT,payload BLOB,state TEXT,owner TEXT,deadline INTEGER,
            client TEXT DEFAULT 'default',route TEXT DEFAULT 'phone',target TEXT,created INTEGER DEFAULT 0,
            attempts INTEGER DEFAULT 0,due INTEGER DEFAULT 0,provider TEXT UNIQUE,priority INTEGER DEFAULT 0)""")
    c.execute("INSERT INTO jobs(id,ref,payload,state,owner,deadline) SELECT * FROM legacy")
    c.execute("DROP TABLE legacy")
    statement=''
    for line in Path('schema.sql').read_text().splitlines():
        statement+=line+'\n'
        if sqlite3.complete_statement(statement):
            c.execute(statement)
            statement=''
    c.execute('PRAGMA user_version=1')

import os, re, sqlite3, time, uuid, secrets
from contextlib import contextmanager
from typing import Literal
from cryptography.fernet import Fernet
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

app = FastAPI(title='GET.WA',version=VERSION)
api_key = os.environ['APP_KEY']
phones = os.environ['PHONE_KEYS'].split(',')
cipher = Fernet(os.environ['DATA_KEY'])
admin = os.getenv('ADMIN_KEY')
keys = [api_key, *phones] + ([admin] if admin else [])
if len(set(keys)) != len(keys) or any(not re.fullmatch('[A-Za-z0-9_-]{32,128}', k) for k in keys):
    raise ValueError('Configure distinct random keys of at least 32 characters')

@app.middleware('http')
async def private(request, call_next):
    size=request.headers.get('content-length','0')
    if not size.isdecimal() or len(size)>10 or int(size)>2_000_000:
        return Response(status_code=413)
    response = await call_next(request)
    response.headers.update({'X-Content-Type-Options':'nosniff','Permissions-Policy':'camera=(), microphone=(), geolocation=()','Cache-Control':'no-store','Referrer-Policy':'no-referrer',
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
            initialize(con)
            con.execute("""CREATE TABLE IF NOT EXISTS presence(
                id TEXT PRIMARY KEY, recent INTEGER, notifications INTEGER, updated INTEGER)""")
            con.execute("CREATE INDEX IF NOT EXISTS jobs_recent ON jobs(created,owner)")
            con.execute("CREATE TABLE IF NOT EXISTS logins(name TEXT PRIMARY KEY,role TEXT,hash TEXT,failures INTEGER DEFAULT 0,locked INTEGER DEFAULT 0)")
            con.execute("CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY,name TEXT,expires INTEGER)")
            con.execute("DELETE FROM sessions WHERE expires<=unixepoch()")
            con.execute("DELETE FROM pairing WHERE expires<=unixepoch()")
            con.execute("DELETE FROM codes WHERE expires<=unixepoch()")
            con.execute("UPDATE jobs SET state='uncertain',payload=NULL WHERE state='sending' AND due<unixepoch()-120")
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
    route: Literal['phone','cloud']='phone'
    device_id: str | None = Field(None,pattern='^[a-f0-9]{12}$')
    media: Literal['image','document','video'] | None=None
    media_url: str | None=Field(None,pattern='^https://',max_length=2048)
    template: str | None=Field(None,pattern='^[a-z0-9_]{1,100}$')
    language: str=Field('en_US',pattern='^[A-Za-z_]{2,10}$')
    parameters: list[str]=Field(default_factory=list,max_length=20)
    channel: Literal['transactional','support'] = 'transactional'

    @model_validator(mode='after')
    def valid(self):
        if bool(self.media)!=bool(self.media_url) or (self.media and self.template):
            raise ValueError('Choose one complete media or template request')
        if self.route=='phone' and (self.template or self.media or self.parameters):
            raise ValueError('Requires cloud')
        if self.route=='cloud' and self.device_id:
            raise ValueError('Phone routing only')
        return self

def client(c,key):
    if secrets.compare_digest(digest(key),digest(api_key)):
        return 'default',int(os.getenv('DEFAULT_QUOTA','10000'))
    r=c.execute("SELECT name,quota FROM clients WHERE hash=? AND enabled=1",(digest(key),)).fetchone()
    if not r:
        raise HTTPException(401)
    return tuple(r)

def normalize(value):
    number = re.sub(r'[ ()-]','',value)
    if number.startswith('0'):
        number = '+60'+number[1:]
    if not re.fullmatch(r'\+[1-9][0-9]{7,14}',number):
        raise HTTPException(422,'Use an international number with + or Malaysian local format')
    return number

def put(c,identity,m,otp=False):
    name,limit=identity
    m.to=normalize(m.to)
    if m.route=='cloud' and not all(os.getenv('META_'+x) for x in ['TOKEN','PHONE_ID','VERSION','SECRET','VERIFY']):
        raise HTTPException(503,'Cloud disabled')
    if m.device_id and m.device_id not in [r['id'] for r in inventory(c)]:
        raise HTTPException(422,'Unknown device')
    data=m.model_dump_json().encode()
    old=c.execute('SELECT * FROM jobs WHERE client=? AND ref=?',(name,m.external_ref)).fetchone()
    if old:
        if old['payload'] and Message.model_validate_json(cipher.decrypt(old['payload']))!=m:
            raise HTTPException(409,'Reference already used')
        return dict(id=old['id'],status=old['state'])
    if c.execute('SELECT count(*) FROM jobs WHERE client=? AND created>unixepoch()-86400',(name,)).fetchone()[0]>=limit:
        raise HTTPException(429)
    mid=uuid.uuid4().hex
    c.execute("""INSERT INTO jobs(id,ref,payload,state,deadline,client,route,target,created,priority)
        VALUES(?,?,?,'queued',unixepoch()+?,?,?,?,unixepoch(),?)""",
        (mid,m.external_ref,cipher.encrypt(data),60*m.ttl_minutes,name,m.route,m.device_id,int(otp)))
    return dict(id=mid,status='queued')

@app.post('/v1/messages')
def enqueue(m:Message,x_api_key:str=Header()):
    with db() as c:
        return put(c,client(c,x_api_key),m)

@app.post('/v1/messages/batch')
def batch(messages:list[Message],x_api_key:str=Header()):
    if not 1<=len(messages)<=100:
        raise HTTPException(422)
    with db() as c:
        identity=client(c,x_api_key)
        return [put(c,identity,m) for m in messages]

@app.get('/v1/messages/{mid}')
def status(mid: str,x_api_key: str = Header()):

    with db() as c:
        row = c.execute('SELECT id,state AS status,ref AS external_ref FROM jobs WHERE id=? AND client=?',(mid,client(c,x_api_key)[0])).fetchone()
        if not row:
            raise HTTPException(404)
        return dict(row)

def device(key,c):
    owner=digest(key)
    if key not in phones and not c.execute("SELECT 1 FROM devices WHERE id=? AND removed=0",(owner,)).fetchone():
        raise HTTPException(401)
    return owner

def inventory(c):
    records={r['id']:dict(r) for r in c.execute("SELECT * FROM devices WHERE removed=0")}
    ids=[digest(k) for k in phones]
    paused={r[0] for r in c.execute("SELECT owner FROM paused")}
    signals={r['id']:dict(r) for r in c.execute("SELECT * FROM presence")}
    return [dict(records.get(k,{}),id=k[:12],paused=k in paused,
                 notifications=signals.get(k,{}).get('notifications')) for k in dict.fromkeys(ids+list(records))]

@app.post('/gateway/claim')
def claim(x_device_key: str = Header()):
    with db() as c:
        owner=device(x_device_key,c)
        if c.execute("SELECT 1 FROM paused WHERE owner=?", (owner,)).fetchone():
            raise HTTPException(403, 'Device paused')
        # Give a less busy, recently seen phone a short head start on unassigned work.
        prefer_other=c.execute("""WITH loads AS (
            SELECT owner,count(*) AS n FROM jobs WHERE created>unixepoch()-3600 AND owner IS NOT NULL GROUP BY owner
          ) SELECT 1 FROM devices d LEFT JOIN loads l ON d.id=l.owner
          WHERE d.id<>? AND removed=0 AND last>unixepoch()-1800 AND battery>=15
          AND NOT EXISTS(SELECT 1 FROM paused WHERE owner=d.id)
          AND NOT EXISTS(SELECT 1 FROM jobs WHERE owner=d.id AND state='claimed')
          AND coalesce(l.n,0)<coalesce((SELECT n FROM loads WHERE owner=?),0) LIMIT 1""",(owner,owner)).fetchone()
        row = c.execute("""SELECT * FROM jobs WHERE (state='queued' AND route='phone' AND (target=? OR (target IS NULL AND created<=unixepoch()-?))) OR
            (state='claimed' AND owner=?) ORDER BY state='claimed' DESC,priority DESC,rowid LIMIT 1""",(owner[:12],10 if prefer_other else 0,owner)).fetchone()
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
    with db() as c:
        owner=device(x_device_key,c)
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
        return {'status':'ok','version':VERSION}

@app.get('/admin')
def console():
    return FileResponse('admin.html')

def identity(key):
    """Resolve the ADMIN_KEY, a staff key or a password session to (name, role)."""
    if not admin:
        raise HTTPException(503,'Set ADMIN_KEY to enable the console')
    if secrets.compare_digest(digest(key),digest(admin)):
        return 'owner','owner'
    with db() as c:
        r=(c.execute('SELECT name,role FROM staff WHERE hash=?',(digest(key),)).fetchone() or
           c.execute("""SELECT l.name,l.role FROM sessions s JOIN logins l ON l.name=s.name
                        WHERE s.hash=? AND s.expires>unixepoch()""",(digest(key),)).fetchone())
    if not r:
        raise HTTPException(401)
    return r['name'],r['role']

def authorize(key,read=False):
    name,role=identity(key)
    if read or role in ('owner','operator'):
        return name
    raise HTTPException(403)

@app.get('/admin/overview')
def overview(x_admin_key: str = Header(),q:str="",offset:int=0):
    actor,role=identity(x_admin_key)
    with db() as c:
        monitor(c)
        stats=[dict(r) for r in c.execute('''SELECT client,route,state,count(*) AS total,sum(attempts) AS attempts
            FROM jobs WHERE created>=unixepoch()-86400 GROUP BY client,route,state ORDER BY total DESC''')]
        alerts=[dict(r) for r in c.execute("SELECT ts,job,state FROM events WHERE state IN ('device_recent','device_stale') ORDER BY n DESC LIMIT 20")]
        counts = dict(c.execute('SELECT state,count(*) FROM jobs GROUP BY state'))
        rows=c.execute("""SELECT id,ref,state,deadline,client,route FROM jobs
          WHERE instr(coalesce(ref,'')||id||client||state,?) ORDER BY rowid DESC LIMIT 100 OFFSET ?""",(q,offset))
        return dict(viewer=role=='viewer',role=role,counts=counts,stats=stats,alerts=alerts, jobs=[dict(r) for r in rows],
                    phones=inventory(c),actor=actor,version=VERSION,now=int(time.time()))

@app.post('/admin/phones/{identifier}/{action}')
def toggle(identifier:str, action:Literal['pause','resume'], x_admin_key:str=Header()):
    actor=authorize(x_admin_key)
    with db() as c:
        matches=[k for k in set([digest(k) for k in phones]+[r[0] for r in c.execute("SELECT id FROM devices WHERE removed=0")]) if k.startswith(identifier) and len(identifier)==12]
    if len(matches)!=1:
        raise HTTPException(404)
    with db() as c:
        sql = 'INSERT OR IGNORE INTO paused VALUES(?)' if action=='pause' else 'DELETE FROM paused WHERE owner=?'
        c.execute(sql,matches)
        log(c,actor,action+" "+identifier)
    return {'paused':action=='pause'}

@app.post('/admin/jobs/{mid}/cancel')
def cancel(mid:str,x_admin_key:str=Header()):
    actor=authorize(x_admin_key)
    with db() as c:
        if not c.execute("""UPDATE jobs SET state='cancelled',payload=NULL
                          WHERE id=? AND state='queued'""",(mid,)).rowcount:
            raise HTTPException(409,'Only queued messages can be cancelled')
        log(c,actor,'cancel '+mid)
    return {'status':'cancelled'}

@app.exception_handler(RequestValidationError)
async def invalid(request,exc):
    return JSONResponse({'detail':'Invalid request fields'},422)

def log(c,actor,action):
    c.execute("INSERT INTO audit VALUES(unixepoch(),?,?)",(actor,action))

def root(key):
    if not admin:
        raise HTTPException(401)
    name,role=identity(key)
    if role!='owner':
        raise HTTPException(401)
    return name

class Account(BaseModel):
    name:str=Field(pattern='^[A-Za-z0-9_-]{1,40}$')
    role:Literal['app','operator','viewer','phone']
    quota:int=Field(1000,ge=1,le=1000000)

@app.post('/admin/accounts')
def add(a:Account,x_admin_key:str=Header()):
    actor=root(x_admin_key)
    if a.name in ('default','owner'):
        raise HTTPException(409)
    key=secrets.token_hex(32)
    with db() as c:
        if a.role=='phone':
            c.execute('INSERT INTO pairing VALUES(?,?,unixepoch()+300)',(digest(key),a.name))
        else:
            table='clients' if a.role=='app' else 'staff'
            if c.execute(f'SELECT 1 FROM {table} WHERE name=?',(a.name,)).fetchone() or (
                    table=='staff' and c.execute('SELECT 1 FROM logins WHERE name=?',(a.name,)).fetchone()):
                raise HTTPException(409)
            if table=='clients':
                c.execute('INSERT INTO clients VALUES(?,?,?,1)',(a.name,digest(key),a.quota))
            else:
                c.execute('INSERT INTO staff VALUES(?,?,?)',(a.name,digest(key),a.role))
        log(c,actor,'issue '+a.role+' '+a.name)
    return {'key':key}

@app.get('/admin/accounts')
def accounts(x_admin_key:str=Header()):
    root(x_admin_key)
    with db() as c:
        return dict(accounts=[dict(r) for r in c.execute("""SELECT name,'app' role,quota FROM clients WHERE enabled=1
        UNION ALL SELECT name,role,NULL FROM staff""")],
                    logins=[dict(r) for r in c.execute('SELECT name,role,locked>unixepoch() AS locked FROM logins ORDER BY name')],audit=[dict(r) for r in c.execute('SELECT * FROM audit ORDER BY rowid DESC LIMIT 100')])

@app.delete('/admin/accounts/{kind}/{name}')
def revoke(kind:Literal['app','staff','phone','login'],name:str,x_admin_key:str=Header()):
    actor=root(x_admin_key)
    with db() as c:
        sql={'app':'UPDATE clients SET enabled=0 WHERE name=?','staff':'DELETE FROM staff WHERE name=?',
             'phone':'UPDATE devices SET removed=1 WHERE substr(id,1,12)=?','login':'DELETE FROM logins WHERE name=?'}[kind]
        if not c.execute(sql,(name,)).rowcount:
            raise HTTPException(404)
        if kind=='login':
            c.execute('DELETE FROM sessions WHERE name=?',(name,))
        log(c,actor,'revoke '+kind+' '+name)
    return {'ok':True}

@app.post('/admin/qr')
def qr(request:dict,x_admin_key:str=Header()):
    root(x_admin_key)
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    from reportlab.graphics import renderSVG
    value=request.get('value','')
    if not re.fullmatch(r'https://[a-zA-Z0-9.:-]+#[0-9a-f]{64}',value):
        raise HTTPException(422)
    widget=QrCodeWidget(value,barWidth=300,barHeight=300)
    drawing=Drawing(300,300)
    drawing.add(widget)
    return Response(renderSVG.drawToString(drawing),media_type='image/svg+xml')

@app.post('/gateway/pair')
def pair(x_pair_key:str=Header()):
    with db() as c:
        row=c.execute('DELETE FROM pairing WHERE hash=? RETURNING label',(digest(x_pair_key),)).fetchone()
        if not row:
            raise HTTPException(401)
        key=secrets.token_hex(32)
        c.execute('INSERT INTO devices(id,label) VALUES(?,?)',(digest(key),row[0]))
        log(c,'phone','paired '+row[0])
        return dict(key=key)

class Pulse(BaseModel):
    battery:int=Field(ge=-1,le=100)
    network:str=Field(max_length=32)
    notifications:int|None=Field(None,ge=0,le=100000)

@app.post('/gateway/heartbeat')
def heartbeat(p:Pulse,x_device_key:str=Header()):
    with db() as c:
        owner=device(x_device_key,c)
        if x_device_key not in phones:
            c.execute('UPDATE devices SET last=unixepoch(),battery=?,network=? WHERE id=?',(p.battery,p.network,owner))
            presence(c,owner,1,p.notifications)
        return dict(version=VERSION,apk=setting(c,'apk',''))

def setting(c,k,default=None):
    row=c.execute("SELECT v FROM management WHERE k=?",(k,)).fetchone()
    return row[0] if row else default

def save(c,k,v):
    c.execute('INSERT OR REPLACE INTO management VALUES(?,?)',(k,v))

@app.get('/admin/releases')
def releases(x_admin_key:str=Header()):
    root(x_admin_key)
    with db() as c:
        return dict(version=VERSION,changelog=Path('CHANGELOG.md').read_text(),**dict(c.execute("SELECT * FROM management")))

@app.post('/admin/releases/{action}')
def manage(action:Literal['check','update','auto-on','auto-off','build','signed'],x_admin_key:str=Header()):
    actor=root(x_admin_key)
    with db() as c:
        if action.startswith('auto-'):
            save(c,'auto',action[5:])
        elif setting(c,'pending'):
            raise HTTPException(409,'Action already pending')
        else:
            save(c,'pending',action)
        log(c,actor,action)
    return {'ok':True}

def manager_auth(key):
    token=os.getenv('MANAGER_KEY','')
    auth(key,[token] if len(token)>=32 else [])

@app.post('/manager/poll')
def poll(state:dict[str,str],x_manager_key:str=Header()):
    manager_auth(x_manager_key)
    with db() as c:
        for k,v in state.items():
            if k in ('latest','backup','checked','next_check','result','build','apk','commit','built_commit'):
                save(c,k,v)
        save(c,'manager',str(int(time.time())))
        action=setting(c,'pending','')
        save(c,'pending','')
        return dict(action=action,auto=setting(c,'auto','off'),version=VERSION)

@app.get('/app')
def apk(x_device_key:str=Header(''),x_admin_key:str=Header('')):
    # root() may open its own connection to check a password session, so call it before db().
    if x_admin_key:
        root(x_admin_key)
    with db() as c:
        if not x_admin_key:
            device(x_device_key,c)
        if not setting(c,'apk') or not Path('/apk/get-wa.apk').is_file():
            raise HTTPException(404)
        return FileResponse('/apk/get-wa.apk',filename='get-wa.apk',media_type='application/vnd.android.package-archive')

def mac(value):
    return hmac.new(os.environ['DATA_KEY'].encode(),value.encode(),'sha256').hexdigest()

class Challenge(BaseModel):
    to:str=Field(max_length=32)

@app.post('/v1/otp')
def challenge(m:Challenge,x_api_key:str=Header()):
    with db() as c:
        identity=client(c,x_api_key)
        name=identity[0]
        if not os.getenv('OTP_TEMPLATE'):
            raise HTTPException(503)
        number=normalize(m.to)
        target=mac(number)
        if c.execute('SELECT 1 FROM codes WHERE client=? AND target=? AND expires>unixepoch()+240',(name,target)).fetchone():
            raise HTTPException(429)
        code=f'{secrets.randbelow(1000000):06d}'
        job=put(c,identity,Message(to=number,route='cloud',body='Authentication',ttl_minutes=5,
            template=os.environ['OTP_TEMPLATE'],language=os.getenv('OTP_LANGUAGE','en_US'),parameters=[code]),True)
        c.execute("UPDATE codes SET left=0 WHERE client=? AND target=?",(name,target))
        c.execute("INSERT INTO codes VALUES(?,?,?,?,unixepoch()+300,5)",(job['id'],name,target,mac(job['id']+code)))
        return job

class Verify(BaseModel):
    id:str
    code:str=Field(pattern='^[0-9]{6}$')

@app.post('/v1/otp/verify')
def verify(m:Verify,x_api_key:str=Header()):
    with db() as c:
        name=client(c,x_api_key)[0]
        r=c.execute('SELECT proof FROM codes WHERE client=? AND id=? AND left>0',(name,m.id)).fetchone()
        ok=bool(r and secrets.compare_digest(r[0],mac(m.id+m.code)))
        if r:
            c.execute('UPDATE codes SET left=CASE WHEN ? THEN 0 ELSE left-1 END WHERE id=?',(ok,m.id))
        return {'verified':ok}

@app.get('/meta')
def subscribe(request:Request):
    q=request.query_params
    token=os.getenv('META_VERIFY')
    if not token or q.get('hub.mode')!='subscribe' or digest(q.get('hub.verify_token',''))!=digest(token):
        raise HTTPException(403)
    return Response(q.get('hub.challenge',''),media_type='text/plain')

@app.post('/meta')
async def inbound(request:Request):
    body=await request.body()
    secret=os.getenv('META_SECRET')
    if not secret or not hmac.compare_digest('sha256='+hmac.new(secret.encode(),body,'sha256').hexdigest(),request.headers.get('x-hub-signature-256','')):
        raise HTTPException(403)
    stages=['sending','accepted','sent','delivered','read']
    with db() as c:
        for entry in json.loads(body).get('entry',[]):
            for change in entry.get('changes',[]):
                value=change.get('value',{})
                if not os.getenv('META_PHONE_ID') or value.get('metadata',{}).get('phone_number_id')!=os.getenv('META_PHONE_ID'):
                    continue
                import_meta(c,value,change.get('field'))
                for s in value.get('statuses',[]):
                    new=s['status']
                    row=c.execute("""SELECT id,state FROM jobs WHERE route='cloud' AND (provider=? OR
                      (provider IS NULL AND id=? AND state IN ('sending','uncertain')))""",(s['id'],s.get('biz_opaque_callback_data'))).fetchone()
                    if not row:
                        continue
                    old=row['state']
                    if old=='uncertain':
                        old='sending'
                    if old in stages and ((new=='failed' and stages.index(old)<3) or (new in stages and stages.index(new)>stages.index(old))):
                        c.execute('UPDATE jobs SET state=?,provider=?,payload=NULL WHERE id=?',(new,s['id'],row['id']))
    return {'ok':True}

def inbox_rows(c,before=0):
    return [json.loads(cipher.decrypt(r[0])) for r in c.execute('SELECT data FROM inbox WHERE (?=0 OR rowid<?) ORDER BY rowid DESC LIMIT 100',(before,before))]

@app.get('/v1/inbox')
def inbox(x_api_key:str=Header(),before_id:str=""):
    with db() as c:
        if client(c,x_api_key)[0]!=os.getenv('INBOX_CLIENT','default'):
            raise HTTPException(403)
        return inbox_rows(c,cursor(c,before_id))

@app.get('/admin/inbox')
def admin_inbox(x_admin_key:str=Header(),before_id:str=""):
    authorize(x_admin_key)
    with db() as c:
        return inbox_rows(c,cursor(c,before_id))

@app.get('/admin/debug')
def debug(x_admin_key:str=Header()):
    root(x_admin_key)
    if not Path('/apk/debug.apk').is_file():
        raise HTTPException(404)
    return FileResponse('/apk/debug.apk',filename='debug.apk')

def presence(c,owner,recent,notifications):
    previous=c.execute('SELECT recent FROM presence WHERE id=?',(owner,)).fetchone()
    c.execute('INSERT OR REPLACE INTO presence VALUES(?,?,?,unixepoch())',(owner,recent,notifications))
    if not previous or previous[0]!=recent:
        c.execute("INSERT INTO events(ts,client,job,state) VALUES(unixepoch(),'default',?,?)",
                  (owner[:12],'device_recent' if recent else 'device_stale'))

def monitor(c):
    for r in c.execute("""SELECT d.id FROM devices d JOIN presence p ON d.id=p.id
        WHERE removed=0 AND p.recent=1 AND last<=unixepoch()-1800""").fetchall():
        presence(c,r[0],0,None)

class Compose(BaseModel):
    to:str=Field(max_length=32)
    body:str=Field(min_length=1,max_length=1000)
    route:Literal['phone','cloud']='phone'
    ref:str=Field(pattern='^[a-f0-9]{32}$')

@app.post('/admin/send')
def send_admin(m:Compose,x_admin_key:str=Header()):
    actor=authorize(x_admin_key)
    if not m.body.strip():
        raise HTTPException(422,'Enter a message')
    with db() as c:
        job=put(c,client(c,api_key),Message(to=m.to,body=m.body,route=m.route,
                  channel='support',external_ref='console-'+m.ref))
        log(c,actor,'queue '+m.route+' '+job['id'])
        return job

def cursor(c,mid):
    if not mid:
        return 0
    row=c.execute('SELECT rowid FROM inbox WHERE id=?',(mid,)).fetchone()
    if not row:
        raise HTTPException(410,'Cursor expired. Refresh the inbox.')
    return row[0]

def record(c,msg,event):
    if not msg.get('id'):
        return 0
    data=cipher.encrypt(json.dumps(msg,ensure_ascii=False).encode())
    added=c.execute('INSERT OR IGNORE INTO inbox VALUES(?,unixepoch(),?)',(msg['id'],data)).rowcount
    if added and event:
        c.execute("INSERT INTO events(ts,client,job,state) VALUES(unixepoch(),?,?,?)",
                  (os.getenv('INBOX_CLIENT','default'),msg['id'],event))
    return added

def import_meta(c,value,field):
    for msg in value.get('messages',[]):
        record(c,dict(msg,source='meta',direction='incoming',peer=msg.get('from') or msg.get('from_user_id')),'received')
    for msg in value.get('message_echoes',[]):
        record(c,dict(msg,source='echo',direction='outgoing',peer=msg.get('to') or msg.get('to_user_id')),'echo')
    if field!='history':
        return
    number=re.sub('[^0-9]','',value['metadata'].get('display_phone_number',''))
    for part in value.get('history',[]):
        if part.get('errors'):
            save(c,'history_error',str(part['errors'][0].get('code','unknown')))
            continue
        for thread in part.get('threads',[]):
            context=thread.get('context') or {}
            peer=thread.get('id') or context.get('wa_id') or context.get('user_id')
            if not peer:
                continue
            for msg in thread.get('messages',[]):
                sender=msg.get('from') or msg.get('from_user_id')
                direction='incoming' if sender==peer else ('outgoing' if number and sender==number else 'unknown')
                record(c,dict(msg,source='history',peer=peer,direction=direction),None)
        meta=part.get('metadata',{})
        save(c,'history_chunk',json.dumps({k:meta.get(k) for k in ('phase','chunk_order','progress')}))
    if value.get('errors'):
        save(c,'history_error',str(value['errors'][0].get('code','unknown')))

@app.get('/admin/history')
def history_info(x_admin_key:str=Header()):
    root(x_admin_key)
    with db() as c:
        return dict(enabled=history_enabled(),request=setting(c,'history_request',''),
                    chunk=setting(c,'history_chunk',''),error=setting(c,'history_error',''))

def history_enabled():
    return os.getenv('META_COEXISTENCE')=='1' and all(os.getenv('META_'+k) for k in ('TOKEN','PHONE_ID','SECRET','VERIFY','VERSION'))

@app.post('/admin/history')
def history_start(x_admin_key:str=Header()):
    import httpx
    actor=root(x_admin_key)
    if not history_enabled():
        raise HTTPException(503,'Configure Meta Coexistence first')
    with db() as c:
        if setting(c,'history_request'):
            raise HTTPException(409,'Already requested. Check the status before trying again.')
        save(c,'history_request','pending')
        log(c,actor,'request history')
    url='https://graph.facebook.com/{}/{}/smb_app_data'.format(os.environ['META_VERSION'],os.environ['META_PHONE_ID'])
    try:
        response=httpx.post(url,headers={'Authorization':'Bearer '+os.environ['META_TOKEN']},
                            json={'messaging_product':'whatsapp','sync_type':'history'},timeout=20)
        if 400<=response.status_code<500 and response.status_code!=408:
            with db() as c:
                save(c,'history_request','')
                save(c,'history_error','HTTP '+str(response.status_code))
            raise HTTPException(502,'Meta rejected the request. Check onboarding and permissions.')
        response.raise_for_status()
        rid=response.json()['request_id']
    except (httpx.HTTPError,KeyError,ValueError,TypeError):
        with db() as c:
            save(c,'history_request','uncertain')
        raise HTTPException(502,'Request outcome unknown. Check Meta before retrying.')
    with db() as c:
        save(c,'history_request',str(rid))
    return {'request_id':rid}

class Preview(BaseModel):
    sender:str=Field(min_length=1,max_length=128)
    text:str=Field(min_length=1,max_length=4096)
    timestamp:int=Field(gt=0,lt=10000000000000)

class Selection(BaseModel):
    messages:list[Preview]=Field(min_length=1,max_length=25)

@app.post('/gateway/import')
def import_selection(batch:Selection,x_device_key:str=Header()):
    with db() as c:
        owner=device(x_device_key,c)
        if not c.execute('SELECT 1 FROM devices WHERE id=? AND removed=0',(owner,)).fetchone() or c.execute('SELECT 1 FROM paused WHERE owner=?',(owner,)).fetchone():
            raise HTTPException(403)
        added=0
        for m in batch.messages:
            mid='preview-'+mac(owner+m.model_dump_json())
            msg={'id':mid,'source':'notification','device':owner[:12],'peer':m.sender,
                 'type':'text','text':{'body':m.text},'direction':'preview','timestamp':m.timestamp//1000}
            added+=record(c,msg,'preview')
        log(c,owner[:12],'import previews '+str(added))
        return {'added':added}

class Transcript(BaseModel):
    chat:str=Field(min_length=1,max_length=128)
    lines:list[str]=Field(min_length=1,max_length=200)

@app.post('/admin/transcript')
def transcript(batch:Transcript,x_admin_key:str=Header()):
    actor=root(x_admin_key)
    if any(not text.strip() or len(text)>16000 for text in batch.lines):
        raise HTTPException(422,'Invalid transcript entry')
    with db() as c:
        added=0
        for text in batch.lines:
            mid='export-'+mac(json.dumps([batch.chat,text]))
            msg=dict(id=mid,source='export',peer=batch.chat,type='text',text={'body':text},direction='archive')
            added+=record(c,msg,None)
        log(c,actor,'archive entries '+str(added))
        return {'added':added}

# The Mac connector has write-only inbox access. Never accept a normal phone or app key.
def linked_config():
    token=os.getenv('LINK_KEY','')
    number=os.getenv('LINK_NUMBER','')
    return bool(re.fullmatch('[a-f0-9]{64}',token) and re.fullmatch('[1-9][0-9]{7,14}',number)
                and token not in keys and token!=os.getenv('MANAGER_KEY'))

def linked_auth(key):
    if not linked_config():
        raise HTTPException(503,'Linked connector not configured')
    auth(key,[os.environ['LINK_KEY']])

@app.get('/admin/linked')
def linked_status(x_admin_key:str=Header()):
    root(x_admin_key)
    with db() as c:
        seen=int(setting(c,'link_seen','0'))
        return dict(configured=linked_config(),mode=setting(c,'link_mode','off'),
                    state=setting(c,'link_state','offline') if time.time()-seen<45 else 'offline',
                    pending=int(setting(c,'link_pending','0')),seen=seen,
                    received=int(setting(c,'link_received','0')),
                    suffix=os.getenv('LINK_NUMBER','')[-4:])

@app.post('/admin/linked/{mode}')
def linked_mode(mode:Literal['on','off','logout'],x_admin_key:str=Header()):
    actor=root(x_admin_key)
    if not linked_config():
        raise HTTPException(503,'Configure LINK_KEY and LINK_NUMBER')
    with db() as c:
        if setting(c,'link_mode')=='logout' and mode!='logout':
            raise HTTPException(409,'Waiting for the Mac to log out')
        save(c,'link_mode',mode)
        log(c,actor,'linked device '+mode)
    return {'mode':mode}

class LinkPulse(BaseModel):
    state:Literal['idle','starting','scan','connected','reconnecting','wrong_account','logged_out','logout_failed','needs_pairing','sync_error']
    pending:int=Field(ge=0)

@app.post('/linked/poll')
def linked_poll(p:LinkPulse,x_link_key:str=Header()):
    linked_auth(x_link_key)
    with db() as c:
        mode=setting(c,'link_mode','off')
        if p.state=='logged_out' and mode=='logout':
            mode='off'
            save(c,'link_mode',mode)
            log(c,'connector','logout acknowledged')
        save(c,'link_state',p.state)
        save(c,'link_pending',str(p.pending))
        save(c,'link_seen',str(int(time.time())))
        return {'mode':mode,'number':os.environ['LINK_NUMBER']}

class LinkedMessage(BaseModel):
    account:str=Field(pattern='^[1-9][0-9]{7,14}$')
    peer:str=Field(pattern=r'^[0-9]{5,30}@(c\.us|lid)$')
    uid:str=Field(min_length=1,max_length=512)
    timestamp:int=Field(gt=0,lt=100000000000)
    kind:Literal['chat','image','video','document','audio','ptt','sticker']
    body:str=Field(max_length=65536)

@app.post('/linked/incoming')
def linked_incoming(m:LinkedMessage,x_link_key:str=Header()):
    linked_auth(x_link_key)
    if m.account!=os.environ['LINK_NUMBER']:
        raise HTTPException(403)
    with db() as c:
        if setting(c,'link_mode')!='on':
            raise HTTPException(409,'Sync disabled')
        mid='linked-'+mac(json.dumps([m.account,m.peer,m.uid]))
        peer=m.peer.removesuffix('@c.us')
        message=dict(id=mid,source='linked',direction='incoming',peer=peer,
                     timestamp=m.timestamp,type='text' if m.kind=='chat' else m.kind,
                     text={'body':m.body})
        if peer.isdigit():
            message['from']=peer
        added=record(c,message,'received')
        if added:
            save(c,'link_received',str(int(time.time())))
        return {'id':mid,'added':added}

# Console sign-in with a username and password. A successful sign-in returns a session token
# that the console sends as X-Admin-Key, so every route keeps its existing role checks.
SESSION_SECONDS=7*24*3600
MAX_FAILURES=5
LOCK_SECONDS=900

def password_hash(password,salt=None):
    salt=salt or secrets.token_bytes(16)
    value=hashlib.scrypt(password.encode(),salt=salt,n=2**14,r=8,p=1,dklen=32)
    return 'scrypt$'+salt.hex()+'$'+value.hex()

def password_matches(password,stored):
    try:
        _,salt,_=stored.split('$')
        return secrets.compare_digest(password_hash(password,bytes.fromhex(salt)),stored)
    except ValueError:
        return False

# Spend the same hashing time for unknown names so responses do not reveal which names exist.
UNKNOWN=password_hash(secrets.token_hex(16))

class Credentials(BaseModel):
    username:str=Field(pattern='^[A-Za-z0-9_-]{1,40}$')
    password:str=Field(min_length=1,max_length=256)

@app.post('/admin/login')
def sign_in(m:Credentials):
    if not admin:
        raise HTTPException(503,'Set ADMIN_KEY to enable the console')
    token=None
    with db() as c:
        r=c.execute('SELECT * FROM logins WHERE name=?',(m.username,)).fetchone()
        if r and r['locked']>time.time():
            password_matches(m.password,UNKNOWN)
            outcome='locked'
        elif r and password_matches(m.password,r['hash']):
            token=secrets.token_hex(32)
            c.execute('UPDATE logins SET failures=0,locked=0 WHERE name=?',(m.username,))
            c.execute('INSERT INTO sessions VALUES(?,?,unixepoch()+?)',(digest(token),m.username,SESSION_SECONDS))
            log(c,m.username,'sign in')
            outcome='ok'
        else:
            if r:
                failures=r['failures']+1
                locked=failures>=MAX_FAILURES
                c.execute('UPDATE logins SET failures=?,locked=? WHERE name=?',
                          (0 if locked else failures,int(time.time())+LOCK_SECONDS if locked else 0,m.username))
                if locked:
                    log(c,m.username,'sign-in locked after failed attempts')
            else:
                password_matches(m.password,UNKNOWN)
            outcome='bad'
    # Raise only after the block so the failure count is committed, not rolled back.
    if outcome=='locked':
        raise HTTPException(429,'Too many failed attempts. Try again in 15 minutes.')
    if outcome=='bad':
        raise HTTPException(401,'Wrong username or password')
    return {'key':token,'expires_in':SESSION_SECONDS}

@app.post('/admin/logout')
def sign_out(x_admin_key:str=Header()):
    with db() as c:
        c.execute('DELETE FROM sessions WHERE hash=?',(digest(x_admin_key),))
    return {'ok':True}

class Login(BaseModel):
    username:str=Field(pattern='^[A-Za-z0-9_-]{1,40}$')
    password:str=Field(min_length=12,max_length=256)
    role:Literal['owner','operator','viewer']

@app.post('/admin/logins')
def save_login(a:Login,x_admin_key:str=Header()):
    actor=root(x_admin_key)
    if a.username in ('default','owner','phone','connector'):
        raise HTTPException(409,'Choose another username')
    stored=password_hash(a.password)
    with db() as c:
        if c.execute('SELECT 1 FROM staff WHERE name=?',(a.username,)).fetchone():
            raise HTTPException(409,'A staff key already uses this name')
        c.execute("""INSERT INTO logins(name,role,hash) VALUES(?,?,?) ON CONFLICT(name)
                     DO UPDATE SET role=excluded.role,hash=excluded.hash,failures=0,locked=0""",(a.username,a.role,stored))
        # A new password or role signs that user out everywhere.
        c.execute('DELETE FROM sessions WHERE name=?',(a.username,))
        log(c,actor,'set sign-in '+a.role+' '+a.username)
    return {'username':a.username,'role':a.role}
