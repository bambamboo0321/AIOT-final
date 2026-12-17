const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
  const p=await browser.newPage({offline:true})
  const requests=[]
  p.on('request',r=>{if(!r.url().startsWith('file:'))requests.push(r.url())})
  p.on('pageerror',e=>{console.error(e);process.exitCode=1})
  await p.goto(require('node:url').pathToFileURL(__dirname+'/H4-Demo.html').href)
  for(const width of [1024,390,320]){
   await p.setViewportSize({width,height:850})
   for(let i=0;i<11;i++){
    assert.equal(await p.getAttribute('body','data-step'),String(i))
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    assert.ok(await p.evaluate(()=>[...document.querySelectorAll('article')].every(card=>{
      const weight=card.querySelector('.reading').getBoundingClientRect()
      const math=card.querySelector('.result').getBoundingClientRect()
      return weight.bottom<=math.top && math.bottom<=card.querySelector('.line').getBoundingClientRect().top
    })), 'overlap at '+width+' step '+i)
    if(i===5)assert.match(await p.innerText('#proof'),/遭拒/)
    if(i===10)assert.match(await p.innerText('#note'),/150 mL.*400 g/)
    if(i===5&&width===1024)await p.screenshot({path:'/private/tmp/h4-trio.png',fullPage:true})
    if(i===10&&width===390)await p.screenshot({path:'/private/tmp/h4-trio-mobile.png',fullPage:true})
    await p.keyboard.press('ArrowRight')
   }
   console.log(width,'11 frames OK')
  }
  await p.click('#play')
  await p.waitForSelector('body[data-step="1"]',{timeout:8000})
  await p.click('#play')
  await p.keyboard.press('ArrowLeft')
  assert.equal(await p.getAttribute('body','data-step'),'0')
  assert.deepEqual(requests,[])
  console.log('Offline, navigation and autoplay OK')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
