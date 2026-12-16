from pathlib import Path
import json,base64
d=Path(__file__).parent
html="""<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>SmartIntake | H4 v0.2 實測回放</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#fcfcfa;color:#1e2228;font:16px/1.65 system-ui,sans-serif}main{max-width:1240px;margin:auto;padding:2vh 4vw}header,nav{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}header{padding-bottom:14px;border-bottom:1px solid #c7cbd1}b{letter-spacing:1px}a{color:#214fc3}article{display:grid;grid-template-columns:31% 65%;gap:4%;align-items:center;min-height:76vh}h1{font-size:clamp(26px,3vw,46px);line-height:1.25;margin:14px 0}p{font-size:19px}small{color:#626973}button{background:white;border:1px solid #c7cbd1;border-radius:3px;color:inherit;font:inherit;cursor:pointer;padding:9px 15px}#go{background:#214fc3;color:white}button:disabled{opacity:.4}progress{height:5px;width:100%;accent-color:#214fc3}img{width:100%;height:73vh;object-fit:contain}section{background:#202932;color:#fff;border-radius:22px;padding:26px;max-height:72vh;overflow:auto}section div{border-bottom:1px solid #40525d;padding:15px 0}section div:last-child{border:none}strong{color:#84dec1}pre{font:16px/1.7 system-ui;white-space:pre-wrap;margin:6px 0}i{font-style:normal;color:#aabdc8;font-size:14px}nav{justify-content:flex-start;margin:20px 0}@media(max-width:760px){article{display:block}img{height:auto}main{padding-bottom:32px}p{font-size:16px}}
</style><main><header><b>SmartIntake　/　H4 v0.2 雙秤使用者切換</b><a href="http://127.0.0.1:18087/" target="_blank">開啟本機操作頁 ↗</a></header>
<article><div><b id="step"></b><h1 id="title"></h1><p id="note"></p><progress id="meter" max="8"></progress><nav><button id="prev">上一步</button><button id="go">下一步 →</button><button id="play">自動播放</button></nav><small id="source"></small></div><div id="view"></div></article>
<footer><small>本機實測回放　·　可用 ← → 換頁　·　換人通知僅寫入本機佇列，未連線正式 Bot 或實體秤。</small></footer></main>
<script>
const photos=PHOTOS;
const pages=[
['T1 建立基準','杯子穩定在 450 g，兩台秤共用 T1 的綁定。'],
['拿起時固定主人','T1 拿起杯子。請記住右方事件編號，接下來這筆事件會一直屬於 T1。'],
['量測中也能換人','T2 切換為自己，兩台秤立即換人。本機通知列出暫停的事件，拿起前的 450 g 仍然保留。'],
['T2 使用自己的杯子','620 g 只設定 T2 的基準，不會覆蓋 T1 的 450 g。'],
['T1 換回來了','秤上仍是 T2 的杯子。這時還不能用 620 g 結算 T1 的事件。'],
['移走舊杯不計飲水','第一次拿起只清空秤面。事件編號維持不變，等待 T1 的杯子放穩。'],
['恢復原事件','T1 放回 300 g。450 − 300 = 150 mL，300 g 同時成為新基準。此時已確認飲水量仍是零。'],
['本人確認才計入','T1 確認後記入 150 mL，T2 仍為 0 mL。整個過程只有一筆飲水事件。']];
const el=id=>document.getElementById(id);let n=0,t;
function render(){
const [title,note]=pages[n];el('step').textContent=(n+1)+' / 8　雙秤操作';el('title').textContent=title;el('note').textContent=note;el('meter').value=n+1;
el('source').textContent='Chrome 操作截圖 · 本機 PostgreSQL · 合成量測';
el('view').innerHTML='<img alt="雙秤操作截圖" src="'+photos[n]+'">';
el('prev').disabled=n===0;el('go').textContent=n===7?'重新開始':'下一步 →';if(n===7)stopPlay()}
function stopPlay(){clearInterval(t);t=null;el('play').textContent='自動播放'}
function move(k){stopPlay();n=Math.max(0,(n+k)%8);render()}
el('prev').onclick=()=>move(-1);el('go').onclick=()=>move(1);
el('play').onclick=()=>{if(t)return stopPlay();if(n===7)move(1);el('play').textContent='暫停';t=setInterval(()=>{n++;render()},6000)}
onkeydown=e=>{if(e.key==='ArrowRight')move(1);if(e.key==='ArrowLeft')move(-1)};render()
</script></html>"""
photos=['data:image/png;base64,'+base64.b64encode((d/f'v2-{i}.png').read_bytes()).decode() for i in range(8)]
(d/'H4-Demo.html').write_text(html.replace('PHOTOS',json.dumps(photos)))
