const fs=require('node:fs')
const path=require('node:path')
const os=require('node:os')
const crypto=require('node:crypto')
const {Client,LocalAuth}=require('whatsapp-web.js')
const {Outbox,incoming}=require('./outbox.cjs')

process.umask(0o077)
const root=path.join(os.homedir(),'Library','Application Support','GET.WA','linked')
fs.mkdirSync(root,{recursive:true,mode:0o700})
process.chdir(root)
const token=fs.readFileSync(path.join(root,'token'),'utf8').trim()
if(!/^[0-9a-f]{64}$/.test(token))throw Error('Invalid connector key')
const file=path.join(root,'encryption-key')
if(!fs.existsSync(file))fs.writeFileSync(file,crypto.randomBytes(32),{flag:'wx'})
const queue=new Outbox(path.join(root,'pending.sqlite'),fs.readFileSync(file))
const pairing=process.argv.includes('--pair')
const browser=process.env.CHROME_PATH||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
fs.accessSync(browser,fs.constants.X_OK)
let client=null,state='idle',mode='off',account='',next=0,attempts=0,started=0,stopping=false
let lastOk=0
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms))
async function api(endpoint,data){
  const res=await fetch('http://127.0.0.1:8765/linked/'+endpoint,{
    method:'POST',redirect:'error',signal:AbortSignal.timeout(8000),
    headers:{'X-Link-Key':token,'Content-Type':'application/json'},body:JSON.stringify(data)})
  if(!res.ok)throw Error('connector request failed')
  return res.json()
}
async function close(){
  const c=client
  client=null
  if(c)await c.destroy().catch(()=>{})
}
async function retry(c){
  if(client!==c)return
  state='reconnecting'
  next=Date.now()+Math.min(120000,3000*2**Math.min(attempts++,6))
  await close()
}
function capture(c,m){
  if(client!==c||state!=='connected'||mode!=='on')return
  try{queue.add(incoming(m,account))}catch{state='sync_error'}
}
async function catchUp(c){
  // Only recover recent direct messages since enrollment. Do not mark chats as read.
  const since=Number(fs.readFileSync('since','utf8'))
  const chats=await c.getChats()
  for(const chat of chats){
    if(client!==c||state!=='connected'||mode!=='on')return
    if(chat.isGroup||!/^\d+@(c\.us|lid)$/.test(chat.id._serialized)||chat.timestamp<since)continue
    const messages=await chat.fetchMessages({limit:50,fromMe:false})
    for(const m of messages)if(m.timestamp>=since)capture(c,m)
  }
}
function start(){
  started=Date.now()
  state='starting'
  const c=new Client({authStrategy:new LocalAuth({dataPath:path.join(root,'profile')}),
    puppeteer:{headless:!pairing,executablePath:browser},authTimeoutMs:90000})
  client=c
  c.on('qr',async()=>{
    if(client!==c)return
    if(!pairing||mode==='logout'){
      state=mode==='logout'?'logout_failed':'needs_pairing'
      next=Date.now()+60000
      await close()
    }else{
      state='scan'
      console.log('Scan the QR in the local Chrome window using WhatsApp Business → Linked devices.')
    }
  })
  c.on('ready',async()=>{
    if(client!==c)return
    if(c.info?.wid?.user!==account){
      state='wrong_account'
      next=Date.now()+60000
      try{await c.logout()}catch{}
      await close()
      return
    }
    attempts=0
    state='connected'
    if(mode==='on'){
      console.log('Connected to the configured business number.')
      catchUp(c).catch(()=>{if(client===c)console.error('Recent chat recovery incomplete')})
    }
  })
  c.on('message',m=>capture(c,m))
  c.on('auth_failure',()=>retry(c))
  c.on('disconnected',()=>retry(c))
  c.initialize().catch(()=>retry(c))
}
async function tick(){
  const cfg=await api('poll',{state,pending:queue.count()})
  lastOk=Date.now()
  if(account && account!==cfg.number){
    await close()
    state='wrong_account'
    return
  }
  account=cfg.number
  mode=cfg.mode
  if(mode==='off'){
    fs.rmSync('since',{force:true})
    await close()
    state='idle'
    next=0
    return
  }
  if(mode==='logout' && state==='connected' && client){
    const c=client
    client=null
    try{
      await c.logout()
      queue.clear()
      fs.rmSync('since',{force:true})
      state='logged_out'
    }catch{
      await c.destroy().catch(()=>{})
      state='logout_failed'
      next=Date.now()+30000
    }
    return
  }
  if(mode==='on'&&!fs.existsSync('since'))fs.writeFileSync('since',String(Math.floor(Date.now()/1000)))
  if(!client&&Date.now()>=next)start()
  if(client&&state==='connected'&&client.pupBrowser?.connected===false)await retry(client)
  if(client&&((state==='starting'&&Date.now()-started>150000)||state==='sync_error'))await retry(client)
  if(mode==='on'&&queue.count())await queue.flush(m=>api('incoming',m),account)
}
async function main(){
  while(!stopping){
    try{await tick()}catch{
      if(Date.now()-lastOk>60000){await close();state='reconnecting'}
      console.error('GET.WA connector unavailable. Retrying locally.')
    }
    await sleep(queue.count()&&mode==='on'?1500:5000)
  }
}
async function shutdown(){
  stopping=true
  await close()
  process.exit(0)
}
process.once('SIGTERM',shutdown)
process.once('SIGINT',shutdown)
main().catch(()=>process.exit(1))
