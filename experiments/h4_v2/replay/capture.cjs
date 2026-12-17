const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const fs=require('node:fs')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
  const p=await browser.newPage({viewport:{width:1024,height:850}})
  p.setDefaultTimeout(4000)
  p.on('pageerror',err=>{console.error(err);process.exitCode=1})
  await p.goto('http://127.0.0.1:18089/')
  await p.waitForSelector('body[data-step]')
  const click=async id=>{
   await p.click('#'+id)
   await p.waitForSelector('#reset:enabled')
   assert.equal(await p.innerText('#error'),'')
  }
  const state=()=>p.evaluate(()=>fetch('/demo/state').then(r=>r.json()))
  const frames=[]
  for(const [grams,status] of [[300,'confirmed'],[320,'rejected'],[450,null],[500,null],[441,null],[440,'confirmed']]){
   await click('reset')
   let eid,mid
   for(let i=0;i<11;i++){
    assert.equal(await p.getAttribute('body','data-step'),String(i))
    const snapshot=await state()
    const {station:s,events:e,meals:m,notices:n}=snapshot
    assert.equal(s.owner,['T1','T1','T1','T2','T2','T3','T1','T1','T1','T1','T1'][i])
    assert.equal(s.version,[1,1,1,2,2,3,4,4,4,4,4][i])
    assert.equal(n.length,s.version-1)
    assert.equal(await p.innerText('#user'),await p.innerText('#food'))
    assert.equal(m.length,i?1:0)
    if(i===1)mid=m[0].id
    if(i){
     assert.equal(m[0].id,mid);assert.equal(m[0].owner,'T1')
     assert.equal(m[0].status,i===10?'complete':'open')
     assert.equal(m[0].before_g,612)
    }
    assert.equal(e.length,i>=2?1:0)
    if(i===2)eid=e[0].id
    if(i>=2){assert.equal(e[0].id,eid);assert.equal(e[0].owner,'T1');assert.equal(e[0].before_g,450)}
    if(i>=3&&i<=7){assert.equal(e[0].state,'suspended');assert.equal(n[0].event_id,eid)}
    if(i===5){
     await click('check')
     assert.match(await p.innerText('#proof'),/NOT_FOUND/)
     assert.deepEqual(await state(),snapshot)
    }
    if(i===7){await p.reload();await p.waitForSelector('body[data-step="7"]');await p.fill('#grams',String(grams))}
    if(i>=8){
     assert.equal(s.baseline,grams);assert.equal(e[0].status,i===8?'pending':status)
     assert.equal(Number(e[0].ml),status?450-grams:0)
    }
    if(i===9&&grams===320)await p.fill('#grams','312')
    if(grams===300)frames.push(snapshot)
    if(i===10){
     assert.equal(m[0].eaten_g,grams===320?300:400)
     assert.equal(m[0].after_session_version,4)
     break
    }
    await click(i===8&&status==='rejected'?'reject':'next')
    if(!status&&i===7)i++
   }
   console.log(grams,status,await p.innerText('#note'))
  }
  await click('reset')
  fs.writeFileSync(__dirname+'/frames.json',JSON.stringify(frames))
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
