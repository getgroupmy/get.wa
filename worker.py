import os,time,json,hmac,httpx,logging
from gateway import db,Message,cipher,monitor

def payload(m,mid,otp):
    data=dict(messaging_product='whatsapp',to=m.to[1:],biz_opaque_callback_data=mid)
    if m.template:
        components=[]
        if m.parameters:
            params=[dict(type='text',text=v) for v in m.parameters]
            components.append(dict(type='body',parameters=params))
            if otp:
                components.append(dict(type='button',sub_type='url',index='0',parameters=params))
        data.update(type='template',template=dict(name=m.template,language=dict(code=m.language),components=components))
    elif m.media:
        data.update(type=m.media)
        data[m.media]=dict(link=m.media_url,caption=m.body)
    else:
        data.update(type='text',text=dict(body=m.body))
    return data

def send():
    with db() as c:
        r=c.execute("""SELECT * FROM jobs WHERE state='queued' AND route='cloud' AND due<=unixepoch()
             ORDER BY priority DESC,rowid LIMIT 1""").fetchone()
        if not r:
            return False
        mid=r['id']
        m=Message.model_validate_json(cipher.decrypt(r['payload']))
        c.execute("UPDATE jobs SET state='sending',attempts=attempts+1,due=unixepoch() WHERE id=?",(mid,))
    state,provider='uncertain',None
    try:
        url='https://graph.facebook.com/'+os.environ['META_VERSION']+'/'+os.environ['META_PHONE_ID']+'/messages'
        res=httpx.post(url,json=payload(m,mid,r['priority']),headers={'Authorization':'Bearer '+os.environ['META_TOKEN']},timeout=12)
        if res.is_success:
            provider=res.json()['messages'][0]['id']
            state='accepted'
        elif res.status_code==429:
            state='queued' if r['attempts']<2 else 'failed'
        elif 400<=res.status_code<500 and res.status_code!=408:
            state='failed'
    except (httpx.ConnectError,httpx.ConnectTimeout):
        state='queued' if r['attempts']<2 else 'failed'
    except (httpx.HTTPError,ValueError,KeyError,IndexError,TypeError):
        pass
    with db() as c:
        c.execute("""UPDATE jobs SET state=?,provider=?,payload=CASE WHEN ?='queued' THEN payload END,
            due=unixepoch()+? WHERE id=? AND state='sending'""",(state,provider,state,15*2**r['attempts'],mid))
    return True

def deliver(hooks):
    if not hooks:
        return False
    with db() as c:
        r=c.execute("""SELECT * FROM events WHERE tries<6 AND due<=unixepoch() AND ts>unixepoch()-86400
            AND client IN ("""+','.join('?' for _ in hooks)+") ORDER BY n LIMIT 1",tuple(hooks)).fetchone()
        if not r:
            return False
        c.execute('UPDATE events SET tries=tries+1,due=unixepoch()+? WHERE n=?',(30*2**r['tries'],r['n']))
    hook=hooks[r['client']]
    if not hook['url'].startswith('https://') or len(hook['secret'])<32:
        raise ValueError('Invalid hook')
    body=json.dumps(dict(event_id=r['n'],id=r['job'],status=r['state'],time=r['ts'])).encode()
    ts=str(int(time.time()))
    sig=hmac.new(hook['secret'].encode(),ts.encode()+b'.'+body,'sha256').hexdigest()
    res=httpx.post(hook['url'],content=body,headers={'Content-Type':'application/json','X-GetWA-Timestamp':ts,'X-GetWA-Signature':'sha256='+sig},timeout=8)
    if res.is_success:
        with db() as c:
            c.execute('UPDATE events SET tries=6 WHERE n=?',(r['n'],))
    return True

if __name__=='__main__':
    hooks=json.loads(os.getenv('HOOKS','{}'))
    next_cleanup=0
    next_monitor=0
    while True:
        try:
            if time.time()>=next_monitor:
                with db() as c:
                    monitor(c)
                next_monitor=time.time()+60
            if time.time()>=next_cleanup:
                with db() as c:
                    c.execute('DELETE FROM inbox WHERE ts<unixepoch()-2592000')
                    c.execute('DELETE FROM events WHERE ts<unixepoch()-2592000')
                next_cleanup=time.time()+3600
            active=send() if os.getenv('META_TOKEN') else False
            if not deliver(hooks) and not active:
                time.sleep(2)
        except Exception as e:
            logging.warning('Worker error: %s',type(e).__name__)
            time.sleep(5)
