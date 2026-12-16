const {chromium}=require('playwright-core');
(async()=>{
const browser=await chromium.launch({channel:'chrome'});
try {
const p=await browser.newPage()
await p.goto(require('node:url').pathToFileURL(__dirname+'/H4-Demo.html').href)
for(let i=0;i<8;i++){
 await p.locator('img').evaluate(img=>img.decode())
 console.log(await p.innerText('#title'))
 await p.keyboard.press('ArrowRight')
}
await p.click('#play')
await p.waitForFunction(()=>document.querySelector('#meter').value===2,null,{timeout:9000})
await p.click('#play')
console.log('Replay OK')
}finally{await browser.close()}
})()
