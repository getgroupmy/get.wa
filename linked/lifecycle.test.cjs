const test=require('node:test')
const assert=require('node:assert/strict')
const {EventEmitter}=require('node:events')
const fs=require('node:fs'),os=require('node:os'),path=require('node:path')
const original=process.cwd(), home=fs.mkdtempSync(path.join(os.tmpdir(),'wa-fixture-'))
const root=path.join(home,'Library','Application Support','GET.WA','linked')
fs.mkdirSync(root,{recursive:true})
fs.writeFileSync(path.join(root,'token'),'a'.repeat(64))
process.env.HOME=home
process.env.CHROME_PATH=process.execPath
const number='60123456789'
let mode='on',loggedOut=false,completed=false
const seen=[]
const {Client}=require('whatsapp-web.js')
assert.equal(typeof require('puppeteer').launch,'function')
assert.ok(new Client() instanceof EventEmitter)
class FakeClient extends EventEmitter{
  async initialize(){
    this.info={wid:{user:number}}
    this.emit('ready')
    this.emit('message',{id:{_serialized:'fixture'},from:'60123450001@c.us',timestamp:1800000000,type:'chat',body:'test'})
  }
  async getChats(){return []}
  async logout(){loggedOut=true}
  async destroy(){}
}
require('whatsapp-web.js').Client=FakeClient
global.fetch=async(url,opts)=>{
  const data=JSON.parse(opts.body)
  if(url.endsWith('/incoming')){
    seen.push(data);mode='logout'
    return {ok:true,json:async()=>({id:'fixture'})}
  }
  if(data.state==='logged_out'){completed=true;mode='off'}
  return {ok:true,json:async()=>({number,mode})}
}
test('connector lifecycle with simulated WhatsApp account and local gateway',async()=>{
  const timeout=global.setTimeout
  global.setTimeout=(f,ms,...args)=>timeout(f,Math.min(ms,10),...args).unref()
  require('./bridge.cjs')
  await new Promise(resolve=>timeout(resolve,300))
  assert.equal(seen.length,1)
  assert.equal(seen[0].body,'test')
  assert.ok(loggedOut&&completed)
  process.chdir(original)
  fs.rmSync(home,{recursive:true,force:true})
})
