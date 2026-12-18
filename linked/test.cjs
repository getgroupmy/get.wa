const test=require('node:test')
const assert=require('node:assert/strict')
const {randomBytes}=require('node:crypto')
const {Outbox,incoming}=require('./outbox.cjs')
const sample={from:'60123456789@c.us',id:{_serialized:'test123'},timestamp:1780000000,type:'chat',body:'private message'}
test('incoming direct chats only',()=>{
  for(const x of [{fromMe:true},{from:'10000@g.us'},{isStatus:true},{broadcast:true},{from:'anything@newsletter'},{isViewOnce:true},{type:'revoked'}]){
    assert.equal(incoming({...sample,...x},'60111111111'),undefined)
  }
  assert.equal(incoming({...sample,from:'123456789@lid'},'60111111111').body,sample.body)
})
test('ciphertext, deduplication, retry, account binding and acknowledgment',async()=>{
  const q=new Outbox(':memory:',randomBytes(32))
  const account='60111111111'
  q.add(incoming(sample,account));q.add(incoming(sample,account))
  assert.equal(q.count(),1)
  assert.ok(!Buffer.from(q.db.prepare('select data from pending').get().data).includes(sample.body))
  await assert.rejects(q.flush(async()=>({id:'no'}),'60122222222'))
  await assert.rejects(q.flush(async()=>({}),account))
  assert.equal(q.count(),1)
  await q.flush(async m=>{assert.equal(m.body,sample.body);return {id:'ok'}},account)
  assert.equal(q.count(),0)
  q.db.close()
})
