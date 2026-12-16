const {chromium}=require('playwright-core');
(async()=>{
const browser=await chromium.launch({channel:'chrome'});
try {
const p=await browser.newPage({viewport:{width:1024,height:920}})
p.setDefaultTimeout(4500)
p.on('pageerror',err=>{console.error(err);process.exitCode=1})
await p.goto('http://127.0.0.1:18087/')
const assert=require('node:assert/strict')
const click=async id=>{await p.click('#'+id);await p.waitForSelector('#reset:enabled');assert.equal(await p.innerText('#error'),'')}
const state=()=>p.evaluate(()=>fetch('/demo/state').then(r=>r.json()))
await click('reset')
for (const [grams,action,status] of [[300,'next','confirmed'],[320,'reject','rejected'],[450,'next',null],[500,'next',null]]) {
 let eid
 for(let i=0;i<=7;i++){
   assert.equal(await p.getAttribute('body','data-step'),String(i))
   const {station:s,events:e,notices:n}=await state()
   assert.equal(s.owner,[2,3].includes(i)?'T2':'T1')
   assert.equal(e.length,i?1:0)
   if(i===1)eid=e[0].id
   if(i){assert.equal(e[0].id,eid);assert.equal(e[0].owner,'T1');assert.equal(Number(e[0].before_g),450)}
   if(i>=2&&i<=5){assert.equal(e[0].state,'suspended');assert.equal(n[0].event_id,eid)}
   if(i===5){await p.reload();await p.waitForSelector('body[data-step="5"]');await p.fill('#grams',String(grams))}
   if(i===6||i===7){assert.equal(Number(s.baseline),grams);assert.equal(e[0].status,i===6?'pending':status);assert.equal(Number(e[0].ml),Math.max(0,450-grams))}
   if(grams===300)await p.locator('main').screenshot({path:__dirname+'/v2-'+i+'.png'})
   if(i===7)break
   await click(i===6?action:'next')
   if(!status&&i===5)i++
 }
 console.log(grams,status,await p.innerText('#title'))
 await click('reset')
}
await p.setViewportSize({width:390,height:844})
for(let i=0;i<8;i++){assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await click('next')}
console.log('mobile ok')
}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
