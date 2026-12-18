from test_gateway import client,api,phones,gateway
import hashlib,hmac,json,os,unittest,sqlite3,tempfile
from unittest.mock import patch,Mock
import worker
from ops import manager

owner={'X-Admin-Key':'d'*32}
message={'to':'0123456789','body':'Test'}
def issue(role,name):
    return client.post('/admin/accounts',headers=owner,json=dict(role=role,name=name,quota=2)).json()['key']

class Features(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env=patch.dict(os.environ,DB=temp.name+'/wa.db',META_PHONE_ID='42',META_SECRET='secret',META_TOKEN='test',
                       META_VERIFY='test',META_VERSION='v1.0',OTP_TEMPLATE='auth',MANAGER_KEY='m'*32)
        env.start()
        self.addCleanup(env.stop)

    def test_pair(self):
        key=issue('phone','KL')
        qr=client.post('/admin/qr',headers=owner,json={'value':'https://wa.example.org#'+key})
        self.assertIn(b'<svg',qr.content)
        def pair():
            return client.post('/gateway/pair',headers={'X-Pair-Key':key})
        headers={'X-Device-Key':pair().json()['key']}
        self.assertEqual(pair().status_code,401)
        self.assertEqual(client.post('/gateway/heartbeat',headers=headers,json=dict(network='wifi',battery=75)).status_code,200)
        phone=client.get('/admin/overview',headers=owner).json()['phones'][-1]
        self.assertEqual(phone['battery'],75)
        client.post('/v1/messages',headers=api,json=dict(message,device_id=phone['id']))
        self.assertIsNone(client.post('/gateway/claim',headers=phones[0]).json())
        self.assertEqual(client.post('/gateway/claim',headers=headers).json()['body'],'Test')
        client.delete('/admin/accounts/phone/'+phone['id'],headers=owner)
        self.assertEqual(client.post('/gateway/claim',headers=headers).status_code,401)

    def test_isolation(self):
        app={'X-API-Key':issue('app','ride')}
        a=client.post('/v1/messages/batch',headers=app,json=[dict(message,external_ref='a'),message]).json()
        self.assertEqual(len(a),2)
        self.assertEqual(client.post('/v1/messages',headers=app,json=message).status_code,429)
        self.assertEqual(client.get('/v1/messages/'+a[0]['id'],headers=api).status_code,404)
        self.assertNotEqual(client.post('/v1/messages',headers=api,json=dict(message,external_ref='a')).json()['id'],a[0]['id'])
        viewer={'X-Admin-Key':issue('viewer','view')}
        self.assertEqual(client.get('/admin/overview',headers=viewer).status_code,200)
        self.assertEqual(client.post('/admin/jobs/'+a[0]['id']+'/cancel',headers=viewer).status_code,403)
        self.assertEqual(client.post('/admin/releases/signed',headers=viewer).status_code,401)

    def test_cloud(self):
        mid=client.post('/v1/otp',headers=api,json={'to':message['to']}).json()['id']
        self.assertIsNone(client.post('/gateway/claim',headers=phones[0]).json())
        with patch('worker.httpx.post',return_value=Mock(is_success=True,json=lambda:{'messages':[{'id':'wa1'}]})) as post:
            worker.send()
            code=post.call_args.kwargs['json']['template']['components'][0]['parameters'][0]['text']
            for expected in [True,False]:
                self.assertEqual(client.post('/v1/otp/verify',headers=api,json=dict(id=mid,code=code)).json()['verified'],expected)
            worker.deliver({'default':dict(url='https://example.org',secret='s'*32)})
            self.assertIn('X-GetWA-Signature',post.call_args.kwargs['headers'])
        value=dict(metadata=dict(phone_number_id='42'),messages=[dict(id='in1',text=dict(body='Hi'))],
                   statuses=[dict(id='wa1',status='read'),dict(id='wa1',status='sent')])
        body=json.dumps(dict(entry=[dict(changes=[dict(value=value)])])).encode()
        self.assertEqual(client.post('/meta',content=body).status_code,403)
        for i in range(2):
            sig='sha256='+hmac.new(b'secret',body,'sha256').hexdigest()
            self.assertEqual(client.post('/meta',content=body,headers={'X-Hub-Signature-256':sig}).status_code,200)
        self.assertEqual(len(client.get('/v1/inbox',headers=api).json()),1)
        self.assertEqual(client.get('/v1/messages/'+mid,headers=api).json()['status'],'read')

    def test_retry(self):
        mid=client.post('/v1/messages',headers=api,json=dict(message,route='cloud')).json()['id']
        with patch('worker.httpx.post',return_value=Mock(is_success=False,status_code=429)):
            worker.send()
            self.assertFalse(worker.send())
        with gateway.db() as c:
            c.execute("UPDATE jobs SET due=0")
        with patch('worker.httpx.post',side_effect=worker.httpx.ReadTimeout('timeout')):
            worker.send()
            self.assertFalse(worker.send())
        self.assertEqual(client.get('/v1/messages/'+mid,headers=api).json()['status'],'uncertain')

    def test_release(self):
        for action in ['auto-on','build']:
            self.assertEqual(client.post('/admin/releases/'+action,headers=owner).status_code,200)
        for expected in ['build','']:
            r=client.post('/manager/poll',headers={'X-Manager-Key':'m'*32},json={}).json()
            self.assertEqual((r['auto'],r['action']),('on',expected))
        with patch.object(manager,'run',return_value='old') as run,patch.object(manager,'clean'),patch.object(manager,'verify',return_value='new'),patch.object(manager,'healthy',side_effect=[False,True]):
            self.assertIn('Rolled back',manager.deploy('v99.1.1'))
            self.assertIn(unittest.mock.call('git','switch','--detach','old'),run.call_args_list)

    def test_migration(self):
        with sqlite3.connect(os.environ['DB']) as c:
            c.execute('CREATE TABLE jobs(id TEXT PRIMARY KEY,ref TEXT UNIQUE,payload BLOB,state TEXT,owner TEXT,deadline INTEGER)')
            c.execute("INSERT INTO jobs VALUES('old','ref',NULL,'skipped',NULL,0)")
        self.assertEqual(client.get('/v1/messages/old',headers=api).json()['status'],'skipped')

    def test_console_compose(self):
        viewer={'X-Admin-Key':issue('viewer','observer')}
        operator={'X-Admin-Key':issue('operator','desk')}
        data=dict(message,ref='1'*32)
        def send(h):
            return client.post('/admin/send',headers=h,json=data)
        self.assertEqual(send(viewer).status_code,403)
        item=send(operator).json()
        self.assertEqual(item['status'],'queued')
        self.assertEqual(send(operator).json(),item)
        report=client.get('/admin/overview',headers=viewer).json()
        self.assertTrue(report['viewer'])
        self.assertEqual(report['stats'][0]['total'],1)
        self.assertNotIn('body',report['jobs'][0])

    def test_phone_transitions(self):
        pairing=issue('phone','Desk')
        key=client.post('/gateway/pair',headers={'X-Pair-Key':pairing}).json()['key']
        pulse=dict(network='mobile',battery=80,notifications=3)
        def beat():
            return client.post('/gateway/heartbeat',headers={'X-Device-Key':key},json=pulse)
        def view():
            return client.get('/admin/overview',headers=owner).json()
        beat()
        beat()
        self.assertEqual(len(view()['alerts']),1)
        self.assertEqual(view()['phones'][-1]['notifications'],3)
        with gateway.db() as c:
            c.execute("UPDATE devices SET last=unixepoch()-1801")
        self.assertEqual(view()['alerts'][0]['state'],'device_stale')
        self.assertIsNone(view()['phones'][-1]['notifications'])
        pulse.pop('notifications')
        beat()
        self.assertEqual([e['state'] for e in view()['alerts']],['device_recent','device_stale','device_recent'])

    def test_balance_and_fallback(self):
        def claim(h):
            return client.post('/gateway/claim',headers=h).json()
        first=client.post('/v1/messages',headers=api,json=message).json()
        self.assertEqual(claim(phones[0])['id'],first['id'])
        client.post('/gateway/report',headers=phones[0],json=dict(id=first['id'],outcome='skipped'))
        pairing=issue('phone','Idle')
        key=client.post('/gateway/pair',headers={'X-Pair-Key':pairing}).json()['key']
        second={'X-Device-Key':key}
        client.post('/gateway/heartbeat',headers=second,json=dict(network='wifi',battery=90))
        pending=client.post('/v1/messages',headers=api,json=message).json()
        self.assertIsNone(claim(phones[0]))
        with gateway.db() as c:
            c.execute('UPDATE jobs SET created=unixepoch()-11 WHERE id=?',(pending['id'],))
        self.assertEqual(claim(phones[0])['id'],pending['id'])
        self.assertIsNone(claim(second))
