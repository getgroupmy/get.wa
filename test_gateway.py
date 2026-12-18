import os, tempfile, unittest
from concurrent.futures import ThreadPoolExecutor
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

tmp = tempfile.TemporaryDirectory()
os.environ.update(ADMIN_KEY='d'*32,APP_KEY='a'*32,PHONE_KEYS='b'*32+','+'c'*32,
                  DB=tmp.name+'/test.db',DATA_KEY=Fernet.generate_key().decode())
import gateway

client = TestClient(gateway.app)
api = {'X-API-Key':'a'*32}
phones = [{'X-Device-Key':x*32} for x in 'bc']

class Gateway(unittest.TestCase):
    def test_console(self):
        headers={'X-Admin-Key':'d'*32}
        url='/admin/overview'
        self.assertEqual(client.get(url,headers={'X-Admin-Key':'a'*32}).status_code,401)
        phone=client.get(url,headers=headers).json()['phones'][0]['id']
        path='/admin/phones/'+phone
        self.assertTrue(client.post(path+'/pause',headers=headers).json()['paused'])
        self.assertEqual(client.post('/gateway/claim',headers=phones[0]).status_code,403)
        self.assertFalse(client.post(path+'/resume',headers=headers).json()['paused'])
        mid=client.post('/v1/messages',headers=api,json={'to':'0123456789','body':'private'}).json()['id']
        self.assertNotIn('private',client.get(url,headers=headers).text)
        cancel='/admin/jobs/'+mid+'/cancel'
        self.assertEqual(client.post(cancel,headers=headers).status_code,200)
        self.assertEqual(client.post(cancel,headers=headers).status_code,409)
        self.assertIsNone(client.post('/gateway/claim',headers=phones[0]).json())

    def test_flow(self):
        data = dict(to='012-345 6789',body='Private text',external_ref='ride1')
        def send():
            return client.post('/v1/messages',headers=api,json=data)
        self.assertEqual(client.post('/v1/messages',headers={'X-API-Key':'bad'},json=data).status_code,401)
        mid = send().json()['id']
        self.assertEqual(send().json()['id'],mid)
        data['body']='Changed'
        self.assertEqual(send().status_code,409)
        with gateway.db() as c:
            self.assertNotIn(b'Private text',c.execute('SELECT payload FROM jobs WHERE id=?',(mid,)).fetchone()[0])
        def claim(h):
            return client.post('/gateway/claim',headers=h).json()
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(claim,phones))
        self.assertEqual(results.count(None),1)
        other=results.index(None)
        self.assertEqual(claim(phones[1-other])['to'],'+60123456789')
        def report(i):
            return client.post('/gateway/report',headers=phones[i],json=dict(id=mid,outcome='operator_confirmed'))
        self.assertEqual(report(other).status_code,409)
        self.assertEqual(report(1-other).status_code,200)
        self.assertEqual(client.get('/v1/messages/'+mid,headers=api).json()['status'],'operator_confirmed')
        data['external_ref']='ride2'
        mid=send().json()['id']
        with gateway.db() as c:
            c.execute('UPDATE jobs SET deadline=0')
        self.assertIsNone(claim(phones[0]))
        self.assertEqual(client.get('/v1/messages/'+mid,headers=api).json()['status'],'expired')

if __name__ == '__main__':
    unittest.main()
