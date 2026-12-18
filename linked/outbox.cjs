const {DatabaseSync}=require('node:sqlite')
const {randomBytes,createCipheriv,createDecipheriv,createHash}=require('node:crypto')

function incoming(m,account){
  if(!m || m.fromMe || m.id?.fromMe || m.isStatus || m.broadcast || m.isViewOnce ||
      !/^\d{5,30}@(c\.us|lid)$/.test(m.from) || !m.id?._serialized ||
      !Number.isSafeInteger(m.timestamp) || m.timestamp<=0 ||
      !['chat','image','video','document','audio','ptt','sticker'].includes(m.type))return
  // Never copy media content, group messages, status updates or notification previews.
  const body=['chat','image','video','document'].includes(m.type)?String(m.body||''):''
  return {account,peer:m.from,uid:m.id._serialized,timestamp:m.timestamp,kind:m.type,
          body:Array.from(body).slice(0,65536).join('')}
}

class Outbox{
  constructor(file,key){
    this.key=key
    this.db=new DatabaseSync(file)
    this.db.exec('PRAGMA secure_delete=ON; CREATE TABLE IF NOT EXISTS pending(id TEXT PRIMARY KEY,data BLOB,created INTEGER)')
  }
  add(m){
    if(!m)return
    const id=createHash('sha256').update(JSON.stringify([m.account,m.peer,m.uid])).digest('hex')
    const iv=randomBytes(12), cipher=createCipheriv('aes-256-gcm',this.key,iv)
    const data=Buffer.concat([iv,cipher.update(JSON.stringify(m)),cipher.final(),cipher.getAuthTag()])
    this.db.prepare('INSERT OR IGNORE INTO pending VALUES(?,?,unixepoch())').run(id,data)
  }
  count(){return this.db.prepare('SELECT count(*) AS n FROM pending').get().n}
  clear(){this.db.exec('DELETE FROM pending')}
  async flush(send,account){
    this.db.exec('DELETE FROM pending WHERE created<unixepoch()-604800')
    for(const row of this.db.prepare('SELECT * FROM pending ORDER BY rowid LIMIT 50').all()){
      const data=Buffer.from(row.data)
      const decipher=createDecipheriv('aes-256-gcm',this.key,data.subarray(0,12))
      decipher.setAuthTag(data.subarray(-16))
      const m=JSON.parse(Buffer.concat([decipher.update(data.subarray(12,-16)),decipher.final()]))
      if(m.account!==account)throw Error('account changed')
      const ack=await send(m)
      if(!ack?.id)throw Error('missing acknowledgment')
      this.db.prepare('DELETE FROM pending WHERE id=?').run(row.id)
    }
  }
}
module.exports={Outbox,incoming}
