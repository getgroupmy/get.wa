from test_gateway import client,api,phones,gateway
import hashlib,hmac,json,os,unittest,sqlite3,tempfile,time
from pathlib import Path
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

    def test_update_panel(self):
        self.assertEqual(manager.decide('check','on','0.6.0','v0.6.1')[1],'Update available · v0.6.1 · installing automatically')
        self.assertEqual(manager.decide('check','off','0.6.0','v0.6.1')[1],'Update available · v0.6.1 · use Install latest verified release')
        self.assertEqual(manager.decide('check','on','0.6.1','v0.6.1'),('report','Already current'))
        self.assertEqual(manager.decide('update','off','0.6.0','v0.6.1'),('install',None))
        self.assertEqual(manager.decide('','on','0.6.0','v0.6.1'),('install',None))
        self.assertEqual(manager.decide('','off','0.6.0','v0.6.1')[0],'report')
        self.assertEqual(manager.decide('update','on','0.6.0',''),('report','Already current'))
        # Scheduled check, then a manual check that keeps the schedule, then a manual check that finds a release.
        configs=[dict(action='',auto='off',version='0.6.0'),dict(action='check',auto='off',version='0.6.0'),
                 dict(action='check',auto='on',version='0.6.0'),dict(action='',auto='on',version='0.6.0'),
                 dict(action='',auto='on',version='0.6.0')]
        tags=iter(['v0.6.0','v0.6.0','v0.6.1','v0.6.1'])
        class Stop(BaseException):
            pass  # the manager loop catches Exception, so stop it with something it does not catch
        with patch.object(manager,'poll',side_effect=configs+[Stop()]) as poll,patch.object(manager,'run',return_value='abc'),\
             patch.object(manager,'latest',side_effect=lambda:next(tags)),patch.object(manager.time,'sleep'),\
             patch.object(manager,'deploy',return_value='Updated to v0.6.1') as deploy,patch.object(manager,'APK'),\
             patch.object(manager.os,'execv',side_effect=Stop),patch.dict(os.environ,WA_DAILY_BACKUP='0'):
            with self.assertRaises(Stop):
                manager.loop()
        sent=[c.args[0] for c in poll.call_args_list]
        self.assertEqual(sent[1]['result'],'Already current')
        self.assertEqual(sent[2]['next_check'],sent[1]['next_check'])
        self.assertEqual(sent[3]['result'],'Update available · v0.6.1 · installing automatically')
        deploy.assert_called_once_with('v0.6.1')
        r=client.post('/manager/poll',headers={'X-Manager-Key':'m'*32},json=dict(next_check=sent[1]['next_check'])).json()
        self.assertEqual(client.get('/admin/releases',headers=owner).json()['next_check'],sent[1]['next_check'])

    def test_failure_reasons(self):
        import subprocess
        self.assertEqual(manager.describe(RuntimeError('Signing configuration incomplete')),'Signing configuration incomplete')
        self.assertEqual(manager.describe(KeyError('WA_SIGNER')),'Missing setting WA_SIGNER')
        self.assertEqual(manager.describe(FileNotFoundError(2,'No such file','gradle')),'Command not found: gradle')
        self.assertEqual(manager.describe(subprocess.CalledProcessError(1,['/opt/gradle/bin/gradle','assembleRelease'])),'gradle exited with code 1')
        self.assertEqual(manager.describe(OSError()),'OSError')
        class Stop(BaseException):
            pass
        with patch.object(manager,'poll',side_effect=[dict(action='signed',auto='off',version='0.6.2'),Stop()]) as poll,\
             patch.object(manager,'run',return_value='abc'),patch.object(manager,'clean'),patch.object(manager.time,'sleep'),\
             patch.object(manager,'APK'),patch.dict(os.environ,{'WA_DAILY_BACKUP':'0','WA_SIGN_FILE':''}):
            with self.assertRaises(Stop):
                manager.loop()
        self.assertEqual(poll.call_args_list[1].args[0]['build'],'Failed · Signing configuration incomplete (see host log)')

    def test_start_reads_keychain(self):
        import subprocess,shutil
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/'ops').mkdir()
            shutil.copy('ops/start.sh',root/'ops/start.sh')
            (root/'ops/manager.py').write_text("import os;print(os.environ.get('WA_SIGN_PASSWORD'),os.environ.get('WA_SIGN_STORE'))")
            (root/'.env').write_text('MANAGER_KEY='+'m'*32+'\n')
            bin=root/'bin'; bin.mkdir()
            (bin/'security').write_text('#!/bin/sh\n[ "$3" = get-wa-android-signing ] && echo secret-pass\n')
            (bin/'security').chmod(0o755)
            env=dict(os.environ,PATH=str(bin)+':'+os.environ['PATH'])
            env.pop('WA_SIGN_PASSWORD',None);env.pop('WA_SIGN_STORE',None)
            out=subprocess.run(['sh',str(root/'ops/start.sh')],env=env,capture_output=True,text=True,check=True).stdout
            self.assertEqual(out.strip(),'secret-pass secret-pass')
            env['WA_SIGN_STORE']='store-pass'
            out=subprocess.run(['sh',str(root/'ops/start.sh')],env=env,capture_output=True,text=True,check=True).stdout
            self.assertEqual(out.strip(),'secret-pass store-pass')
            (bin/'security').write_text('#!/bin/sh\nexit 44\n')
            env.pop('WA_SIGN_STORE')
            out=subprocess.run(['sh',str(root/'ops/start.sh')],env=env,capture_output=True,text=True,check=True).stdout
            self.assertEqual(out.strip(),'None None')

    def test_signing_password_from_keychain(self):
        calls={}
        def run(*cmd,**kw):
            if cmd[0]=='security':
                return 'keychain-pass'
            if cmd[0]=='gradle':
                calls['env']=kw['env']
            return 'abc'
        with patch.object(manager,'run',side_effect=run),patch.object(manager,'clean'),patch.object(manager.sys,'platform','darwin'),\
             patch.dict(os.environ,{'WA_SIGN_FILE':'/keys/release.jks','WA_SIGN_ALIAS':'getwa'}):
            os.environ.pop('WA_SIGN_PASSWORD',None);os.environ.pop('WA_SIGN_STORE',None)
            with self.assertRaisesRegex(RuntimeError,'No signed APK produced'):
                manager.build(True)
        self.assertEqual((calls['env']['WA_SIGN_PASSWORD'],calls['env']['WA_SIGN_STORE']),('keychain-pass','keychain-pass'))
        with patch.object(manager,'run',side_effect=OSError),patch.object(manager.sys,'platform','darwin'):
            self.assertEqual(manager.keychain_password(),'')
        with patch.object(manager.sys,'platform','linux'):
            self.assertEqual(manager.keychain_password(),'')

    def test_app_download_with_password_session(self):
        client.post('/admin/logins',headers=owner,json=dict(username='apkowner',role='owner',password='correct horse battery'))
        session={'X-Admin-Key':client.post('/admin/login',json=dict(username='apkowner',password='correct horse battery')).json()['key']}
        with tempfile.TemporaryDirectory() as d:
            apk=Path(d)/'get-wa.apk'
            apk.write_bytes(b'PK-test-apk')
            real=Path
            def at(value,*rest):
                return real(apk) if str(value)=='/apk/get-wa.apk' else real(value,*rest)
            client.post('/manager/poll',headers={'X-Manager-Key':'m'*32},json=dict(apk='1797876480'))
            with patch('gateway.Path',side_effect=at),patch('gateway.FileResponse',side_effect=lambda path,**kw:gateway.Response(real(apk).read_bytes())):
                started=time.time()
                r=client.get('/app',headers=session)
                self.assertEqual((r.status_code,r.content),(200,b'PK-test-apk'))
                self.assertLess(time.time()-started,5)
                self.assertEqual(client.get('/app',headers={'X-Admin-Key':'x'*32}).status_code,401)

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

    def test_history_import(self):
        with patch.dict(os.environ,META_COEXISTENCE='1'),patch('httpx.post',return_value=Mock(status_code=200,json=lambda:{'request_id':'session'})) as post:
            self.assertEqual(client.post('/admin/history',headers=owner).json()['request_id'],'session')
            self.assertEqual(client.post('/admin/history',headers=owner).status_code,409)
            self.assertEqual(post.call_count,1)
        def hook(field,**data):
            data['metadata']=dict(phone_number_id='42',display_phone_number='+60 111111111')
            raw=json.dumps(dict(entry=[dict(changes=[dict(field=field,value=data)])])).encode()
            sig=hmac.new(b'secret',raw,'sha256').hexdigest()
            self.assertEqual(client.post('/meta',content=raw,headers={'x-hub-signature-256':'sha256='+sig}).status_code,200)
        peer='60122222222'
        msgs=[{'id':str(i),'from':peer if i%2 else '60111111111','text':{'body':'history'}} for i in range(102)]
        for _ in range(2):
            hook('history',history=[dict(metadata=dict(phase=1,progress=100),threads=[dict(id=peer,messages=msgs)])])
        hook('smb_message_echoes',message_echoes=[dict(id='echo',to=peer)])
        first=client.get('/admin/inbox',headers=owner).json()
        self.assertEqual(len(first),100)
        self.assertEqual(first[0]['direction'],'outgoing')
        self.assertEqual(first[1]['direction'],'incoming')
        self.assertEqual(first[2]['direction'],'outgoing')
        self.assertEqual(len(client.get('/v1/inbox',params=dict(before_id=first[-1]['id']),headers=api).json()),3)
        with gateway.db() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM events WHERE state='received'").fetchone()[0],0)

    def test_preview_import(self):
        key=issue('phone','Test')
        dev=client.post('/gateway/pair',headers={'X-Pair-Key':key}).json()['key']
        h={'X-Device-Key':dev}
        sample={'messages':[dict(sender='Customer',text='private sample',timestamp=1770000000000)]}
        def upload(headers):
            return client.post('/gateway/import',headers=headers,json=sample)
        self.assertEqual(upload(phones[0]).status_code,403)
        self.assertEqual(upload(h).json()['added'],1)
        self.assertEqual(upload(h).json()['added'],0)
        with gateway.db() as c:
            self.assertNotIn(b'private sample',c.execute('SELECT data FROM inbox').fetchone()[0])
        self.assertEqual(client.get('/v1/inbox',headers={'X-API-Key':issue('app','other')}).status_code,403)
        self.assertEqual(client.get('/admin/inbox',headers={'X-Admin-Key':issue('viewer','readonly')}).status_code,403)
        item=client.get('/admin/inbox',headers=owner).json()[0]
        self.assertEqual(item['source'],'notification')
        self.assertEqual(item['text']['body'],'private sample')
        client.post('/admin/phones/'+item['device']+'/pause',headers=owner)
        self.assertEqual(upload(h).status_code,403)

    def test_export(self):
        data=dict(chat='Company',lines=['12/12/26, 09:00 - Customer: Test'])
        operator={'X-Admin-Key':issue('operator','user')}
        self.assertEqual(client.post('/admin/transcript',headers=operator,json=data).status_code,401)
        for n in [1,0]:
            self.assertEqual(client.post('/admin/transcript',headers=owner,json=data).json()['added'],n)
        self.assertEqual(client.get('/admin/inbox',headers=operator).json()[0]['source'],'export')

    def test_linked_device(self):
        headers={'X-Link-Key':'f'*64}
        msg=dict(account='60111111111',peer='60122222222@c.us',uid='abc',timestamp=1780000000,kind='chat',body='secret body')
        def push(h=headers):
            return client.post('/linked/incoming',headers=h,json=msg)
        def mode(action,h=owner):
            return client.post('/admin/linked/'+action,headers=h)
        def poll(state):
            return client.post('/linked/poll',headers=headers,json=dict(state=state,pending=0)).json()
        self.assertEqual(push().status_code,503)
        with patch.dict(os.environ,LINK_NUMBER=msg['account'],LINK_KEY='f'*64):
            self.assertEqual(push().status_code,409)
            self.assertEqual(mode('on',{'X-Admin-Key':issue('operator','desk')}).status_code,401)
            self.assertEqual(mode('on').status_code,200)
            self.assertEqual(poll('connected')['mode'],'on')
            self.assertEqual(push({'X-Link-Key':'a'*64}).status_code,401)
            self.assertEqual(push().json()['added'],1)
            self.assertEqual(push().json()['added'],0)
            self.assertEqual(client.get('/v1/inbox',headers=api).json()[0]['from'],'60122222222')
            msg['peer']='12345678@g.us'
            self.assertEqual(push().status_code,422)
            msg['peer']='12345678@lid'
            msg['account']='60122222222'
            self.assertEqual(push().status_code,403)
            msg['account']='60111111111'
            mode('off')
            self.assertEqual(push().status_code,409)
            mode('logout')
            self.assertEqual(mode('on').status_code,409)
            self.assertEqual(poll('logged_out')['mode'],'off')

    def test_password_sign_in(self):
        def save(name,role,password='correct horse battery',headers=owner):
            return client.post('/admin/logins',headers=headers,json=dict(username=name,role=role,password=password))
        def sign_in(name,password='correct horse battery'):
            return client.post('/admin/login',json=dict(username=name,password=password))
        self.assertEqual(save('kabeer','owner',password='short').status_code,422)
        self.assertEqual(save('owner','owner').status_code,409)
        self.assertEqual(save('kabeer','owner').status_code,200)
        self.assertEqual(sign_in('kabeer','wrong').status_code,401)
        self.assertEqual(sign_in('nobody').status_code,401)
        session=sign_in('kabeer').json()
        self.assertEqual(session['expires_in'],7*24*3600)
        admin={'X-Admin-Key':session['key']}
        # An owner sign-in can do owner work and is recorded by name.
        self.assertEqual(client.get('/admin/overview',headers=admin).json()['role'],'owner')
        self.assertEqual(save('desk','operator',headers=admin).status_code,200)
        audit=client.get('/admin/accounts',headers=admin).json()
        self.assertIn('kabeer · set sign-in operator desk',[a['actor']+' · '+a['action'] for a in audit['audit']])
        self.assertEqual({(l['name'],l['role']) for l in audit['logins']},{('kabeer','owner'),('desk','operator')})
        # An operator sign-in keeps operator limits.
        desk={'X-Admin-Key':sign_in('desk').json()['key']}
        self.assertEqual(client.get('/admin/inbox',headers=desk).status_code,200)
        self.assertEqual(client.get('/admin/accounts',headers=desk).status_code,401)
        self.assertEqual(save('x','owner',headers=desk).status_code,401)
        viewer={'X-Admin-Key':sign_in('desk').json()['key']}
        save('desk','viewer')
        # Changing a role or password ends existing sessions.
        self.assertEqual(client.get('/admin/inbox',headers=viewer).status_code,401)
        viewer={'X-Admin-Key':sign_in('desk').json()['key']}
        self.assertTrue(client.get('/admin/overview',headers=viewer).json()['viewer'])
        self.assertEqual(client.get('/admin/inbox',headers=viewer).status_code,403)
        # Names cannot be shared with staff keys.
        self.assertEqual(client.post('/admin/accounts',headers=owner,json=dict(role='operator',name='desk')).status_code,409)
        issue('viewer','screen')
        self.assertEqual(save('screen','viewer').status_code,409)
        # Five wrong passwords lock the name, even for the right password, until the owner resets it.
        for _ in range(5):
            self.assertEqual(sign_in('desk','wrong').status_code,401)
        self.assertEqual(sign_in('desk').status_code,429)
        save('desk','viewer')
        viewer={'X-Admin-Key':sign_in('desk').json()['key']}
        self.assertEqual(client.get('/admin/overview',headers=viewer).status_code,200)
        # Sign out and revocation end sessions.
        client.post('/admin/logout',headers=admin)
        self.assertEqual(client.get('/admin/overview',headers=admin).status_code,401)
        self.assertEqual(client.delete('/admin/accounts/login/desk',headers=owner).status_code,200)
        self.assertEqual(client.get('/admin/overview',headers=viewer).status_code,401)
        self.assertEqual(sign_in('desk').status_code,401)
