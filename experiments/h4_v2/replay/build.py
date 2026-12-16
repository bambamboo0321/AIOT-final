from pathlib import Path
import json,base64
d=Path(__file__).parent
html="""<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>SmartIntake | H4 v0.2 實測回放</title>
<style>
:root {
  --bg: #fcfcfa;
  --card: #FFFFFF;
  --text: #1e2228;
  --muted: #626973;
  --line: #d4d6d8;
  --border: #c7cbd1;
  --input: #a5adbd;
  --accent: #214fc3;
  --accent-soft: #E8EFFC;
  --accent-ink: #214fc3;
  --warn-bg: #FFF7ED;
  --warn-ink: #a6500b;
  --chip: #eef2fb;
  font-family: "Inter", "PingFang TC", "Noto Sans TC", system-ui, sans-serif;
  font-size: 14px;
  color: var(--text);
  background: #fcfcfa;
}
* { box-sizing: border-box; }
body { margin: 0; }
button, input { font-family: inherit; font-size: inherit; color: inherit; }
a { color: #214fc3; text-decoration: none; }
.title { margin: 4px 0 0; font-size: 26px; font-weight: 700; }
.h2 { margin: 0; font-size: 16px; font-weight: 700; }
.muted { color: var(--muted); }
.small { font-size: 13px; }
.tiny { font-size: 11px; }
.error { color: #B91C1C; }
.card { box-shadow:inset 0 0 0 1px #e5e7ec; background: var(--card); border-radius: 20px; padding: 20px; }
.unit { font-size: 15px; font-weight: 500; color: var(--muted); }
.btn:disabled { opacity: .45; cursor: not-allowed; }
.btn-primary { background: var(--accent); color: #fff; font-weight: 500; }
.btn-light { background: #fff; color: var(--text); border: 1px solid var(--border); }
.btn-lg { height: 52px; border-radius: 14px; font-size: 16px; }
.btn-sm { height: 36px; padding: 0 12px; white-space: nowrap; flex: none; }
.link-btn { background: none; border: 0; color: #214fc3; cursor: pointer; padding: 8px 0; }
.input:focus { outline: 2px solid var(--accent); outline-offset: -1px; }
.input-num { width: 96px; text-align: right; font-weight: 700; font-size: 17px; }
.pill { font-size: 12px; color: var(--muted); background: var(--chip); padding: 3px 8px; border-radius: 999px; white-space: nowrap; }
.live-weight { font-size: 24px; font-weight: 700; display: flex; align-items: baseline; gap: 2px; }
.live-weight.off { color: #757d89; }
.dot-stable { width: 8px; height: 8px; border-radius: 50%; background: #16A34A; margin-left: 6px; align-self: center; }
.btn {
  display:inline-flex;align-items:center;justify-content:center;gap:8px;
  min-height:44px;padding:0 16px;border-radius:10px;border:0;cursor:pointer;
}
.btn.btn-light {border:1px solid var(--border)}
.btn.btn-lg {border-radius:14px}
.btn:hover:not(:disabled) {filter:brightness(.94)}
button:focus-visible, a:focus-visible {outline:2px solid var(--accent);outline-offset:3px}

body {background:var(--bg);line-height:1.55}
main {max-width:1240px;margin:auto;padding:24px 20px}
header,nav {display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
header {padding:0 0 18px;border-bottom:1px solid var(--line)}
article {display:grid;grid-template-columns:32% 68%;align-items:center;min-height:75vh}
article>div:first-child {box-shadow:inset 0 0 0 1px #e5e7ec;background:var(--card);padding:24px;border-radius:20px}
h1 {font-size:26px;line-height:1.3;margin:8px 0}
p {color:var(--muted);font-size:16px}
small {font-size:12px;color:var(--muted)}
#step {color:var(--accent-ink);font-size:13px}
progress {width:100%;height:6px;accent-color:var(--accent)}
nav {justify-content:flex-start;margin:16px 0}
nav .btn {padding:0 12px}
img {width:100%;display:block;max-height:75vh;object-fit:contain}
footer {padding-top:12px;border-top:1px solid var(--line)}
@media(max-width:800px){article{display:block;margin:16px 0;min-height:0}article>div:first-child{padding:18px}main{padding:20px 12px}nav .btn{padding:0 9px}}
</style><main><header><b>SmartIntake　/　H4 v0.2 雙秤使用者切換</b><a href="http://127.0.0.1:18087/" target="_blank">開啟本機操作頁 ↗</a></header>
<article><div><b id="step"></b><h1 id="title"></h1><p id="note"></p><progress id="meter" max="8"></progress><nav><button class="btn btn-light" id="prev">上一步</button><button class="btn btn-primary" id="go">下一步 →</button><button class="btn btn-light" id="play">自動播放</button></nav><small id="source"></small></div><div id="view"></div></article>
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
