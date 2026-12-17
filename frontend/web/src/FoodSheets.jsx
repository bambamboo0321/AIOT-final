import { useEffect, useRef, useState } from "react";
import { AuthError } from "./api.js";
import {
  aiEstimate, completeManually, errorText, getContainerTypes, photoCandidates, searchFood, tagFood,
} from "./foodApi.js";
import { PhotoReadError, preparePhoto } from "./photo.js";

const STATES = [
  { id: "cooked", label: "熟" },
  { id: "raw", label: "生" },
  { id: "dried", label: "乾燥" },
  { id: "na", label: "不適用（飲料、便當…）" },
];
const NUTRIENT_FIELDS = [
  ["kcal", "熱量", "kcal"], ["protein_g", "蛋白質", "g"], ["carb_g", "碳水", "g"], ["fat_g", "脂肪", "g"],
];

function Sheet({ title, onClose, children }) {
  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <section className="sheet" role="dialog" aria-label={title} onClick={(e) => e.stopPropagation()}>
        <div className="row between center-y">
          <h2 className="h2">{title}</h2>
          <button className="link-btn" onClick={onClose}>關閉</button>
        </div>
        {children}
      </section>
    </div>
  );
}

function Per100Editor({ value, onChange }) {
  return (
    <div className="grid2">
      {NUTRIENT_FIELDS.map(([k, label, unit]) => (
        <div key={k} className="col gap-4">
          <label className="muted small" htmlFor={`n-${k}`}>{label}（每 100 g，{unit}）</label>
          <input
            id={`n-${k}`} className="input" inputMode="decimal"
            value={value[k] ?? ""} onChange={(e) => onChange({ ...value, [k]: e.target.value })}
          />
        </div>
      ))}
    </div>
  );
}

const toPer100 = (v) => {
  const out = {};
  for (const [k] of NUTRIENT_FIELDS) {
    const n = Number(v[k]);
    if (v[k] === "" || v[k] === undefined || !Number.isFinite(n) || n < 0) return null;
    out[k] = n;
  }
  return out;
};

// 標記食物：資料庫 → AI 估算（必要時確認數值）→ 手動輸入 (contracts/food.md 4.3, 4.4)
export function TagSheet({ record, onClose, onSaved, onAuthLost }) {
  const [mode, setMode] = useState("search"); // search | ai | manual
  const [q, setQ] = useState("");
  const [results, setResults] = useState(null);
  const [state, setState] = useState("cooked");
  const [estimate, setEstimate] = useState(null);
  const [name, setName] = useState("");
  const [per100, setPer100] = useState({});
  const [busy, setBusy] = useState(false);
  const [photoBusy, setPhotoBusy] = useState(false); // only the photo request, so a text search keeps the label
  const [message, setMessage] = useState("");
  const [photoOptions, setPhotoOptions] = useState(null); // candidates from a photo, never auto-picked
  const fileRef = useRef(null);

  const fail = (err) => {
    if (err instanceof AuthError) return onAuthLost();
    if (err instanceof PhotoReadError) return setMessage("讀不到這張照片，請換一張或改用文字搜尋。");
    setMessage(errorText(err));
    if (err.code === "ESTIMATE_REJECTED") { setMode("manual"); setName(q.trim()); }
  };

  async function doSearch(e) {
    e?.preventDefault();
    const term = q.trim();
    if (!term) return;
    setBusy(true); setMessage("");
    try { setResults(await searchFood(term)); } catch (err) { fail(err); } finally { setBusy(false); }
  }

  async function doPhoto(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBusy(true); setPhotoBusy(true); setMessage(""); setPhotoOptions(null);
    try {
      const res = await photoCandidates(await preparePhoto(file));
      if (!res.is_food || res.candidates.length === 0) setMessage("照片裡看不出食物，請改用文字搜尋。");
      else setPhotoOptions(res.candidates);
    } catch (err) { fail(err); } finally { setBusy(false); setPhotoBusy(false); }
  }

  // The user taps a candidate: its name and state fill the search; nothing is saved yet.
  async function pickCandidate(c) {
    setQ(c.name); setState(c.state); setPhotoOptions(null);
    setBusy(true); setMessage("");
    try { setResults(await searchFood(c.name)); } catch (err) { fail(err); } finally { setBusy(false); }
  }

  async function save(body) {
    setBusy(true); setMessage("");
    try { onSaved(await tagFood(record.id, body)); } catch (err) { fail(err); } finally { setBusy(false); }
  }

  async function doEstimate() {
    setBusy(true); setMessage("");
    try {
      const est = await aiEstimate(q.trim(), state);
      setEstimate(est);
      setName(est.name);
      setPer100({ ...est.per_100g });
    } catch (err) { fail(err); } finally { setBusy(false); }
  }

  function saveEdited(aiId) {
    const values = toPer100(per100);
    if (!name.trim() || !values) return setMessage("請填寫名稱與四項營養素（不可為負）。");
    save({ name: name.trim(), per_100g: values, ...(aiId ? { ai_estimate_id: aiId } : {}) });
  }

  return (
    <Sheet title="標記食物" onClose={onClose}>
      <p className="muted tiny">營養素由後端依吃掉的重量計算；可以之後再標記或重新標記。</p>

      {mode === "search" && (
        <>
          <form className="row gap-8" onSubmit={doSearch}>
            <input className="input flex1" placeholder="例如：白飯、雞腿便當" value={q} maxLength={50}
              onChange={(e) => setQ(e.target.value)} aria-label="搜尋食品" autoFocus />
            <button className="btn btn-dark" disabled={busy || !q.trim()}>搜尋</button>
          </form>
          <input ref={fileRef} type="file" accept="image/*" capture="environment" hidden onChange={doPhoto} />
          <button className="btn btn-light" disabled={busy} onClick={() => fileRef.current?.click()}>
            {photoBusy ? "辨識中…" : "拍照辨識"}
          </button>
          {photoOptions && (
            <div className="stack-10">
              <div className="small">可能是哪一個？請點選確認（AI 可能會認錯）：</div>
              <div className="chips">
                {photoOptions.map((c) => (
                  <button key={`${c.name}-${c.state}`} className="chip" disabled={busy} onClick={() => pickCandidate(c)}>
                    {c.name}（{STATES.find((s) => s.id === c.state)?.label}）
                  </button>
                ))}
              </div>
              <div className="muted tiny">照片只用來辨識，不會儲存。</div>
            </div>
          )}
          {results && (
            <div className="result-list">
              {results.length === 0 && <div className="muted small">資料庫沒有「{q.trim()}」。</div>}
              {results.map((r) => (
                <button key={r.food_id} className="result" disabled={busy} onClick={() => save({ food_id: r.food_id })}>
                  <span>{r.name}</span>
                  <span className="muted tiny">{r.per_100g.kcal ?? "—"} kcal／100 g</span>
                </button>
              ))}
              {results.length > 0 && <div className="muted tiny">來源：衛福部食品營養成分資料庫</div>}
            </div>
          )}
          {results && (
            <div className="row gap-8">
              <button className="btn btn-light flex1" onClick={() => { setMode("ai"); setMessage(""); }} disabled={!q.trim()}>
                用 AI 估算「{q.trim()}」
              </button>
              <button className="btn btn-light" onClick={() => { setMode("manual"); setName(q.trim()); setMessage(""); }}>
                手動輸入
              </button>
            </div>
          )}
        </>
      )}

      {mode === "ai" && !estimate && (
        <div className="stack-10">
          <div className="small">「{q.trim()}」是哪一種狀態？</div>
          <div className="chips">
            {STATES.map((s) => (
              <button key={s.id} className={state === s.id ? "chip on" : "chip"} onClick={() => setState(s.id)}>{s.label}</button>
            ))}
          </div>
          <button className="btn btn-dark" disabled={busy} onClick={doEstimate}>{busy ? "估算中…" : "開始估算"}</button>
          <button className="link-btn" onClick={() => setMode("search")}>← 回到搜尋</button>
        </div>
      )}

      {mode === "ai" && estimate && (
        <div className="stack-10">
          <div className="row between center-y">
            <b>{estimate.name}</b>
            <span className="pill ai-pill">AI 估算</span>
          </div>
          {estimate.needs_review ? (
            <>
              <div className="notice warn small">AI 對這個結果不夠有把握，請確認或修改數值後再儲存。</div>
              <Per100Editor value={per100} onChange={setPer100} />
              <button className="btn btn-dark" disabled={busy} onClick={() => saveEdited(estimate.estimate_id)}>確認並儲存</button>
            </>
          ) : (
            <>
              <div className="nutrients">
                {NUTRIENT_FIELDS.map(([k, label, unit]) => (
                  <div key={k}><div className="muted small">{label}</div><div className="num">{estimate.per_100g[k]}</div><div className="muted tiny">{unit}／100 g</div></div>
                ))}
              </div>
              <div className="row gap-8">
                <button className="btn btn-dark flex1" disabled={busy} onClick={() => save({ ai_estimate_id: estimate.estimate_id })}>使用這個估算</button>
                <button className="btn btn-light" onClick={() => setEstimate({ ...estimate, needs_review: true })}>修改數值</button>
              </div>
            </>
          )}
        </div>
      )}

      {mode === "manual" && (
        <div className="stack-10">
          <label className="muted small" htmlFor="food-name">食物名稱</label>
          <input id="food-name" className="input" value={name} maxLength={100} onChange={(e) => setName(e.target.value)} />
          <Per100Editor value={per100} onChange={setPer100} />
          <button className="btn btn-dark" disabled={busy} onClick={() => saveEdited(null)}>儲存（手動輸入）</button>
          <button className="link-btn" onClick={() => setMode("search")}>← 回到搜尋</button>
        </div>
      )}

      {message && <div className="error small">{message}</div>}
      <button className="link-btn" onClick={onClose}>稍後再標記</button>
    </Sheet>
  );
}

// 補記：04:00 後未完成的紀錄 (contracts/food.md 4.5)
export function CompleteSheet({ record, onClose, onSaved, onAuthLost }) {
  const [method, setMethod] = useState("container_type");
  const [types, setTypes] = useState([]);
  const [typeId, setTypeId] = useState("");
  const [grams, setGrams] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    getContainerTypes().then((t) => { setTypes(t); if (t[0]) setTypeId(String(t[0].id)); })
      .catch((err) => (err instanceof AuthError ? onAuthLost() : setMessage(errorText(err))));
  }, [onAuthLost]);

  async function submit() {
    let value = null;
    if (method === "container_type") value = typeId;
    if (method === "container_weight" || method === "eaten_g") {
      value = Number(grams);
      if (grams === "" || !Number.isFinite(value) || value < 0) return setMessage("請輸入公克數。");
    }
    setBusy(true); setMessage("");
    try { onSaved(await completeManually(record.id, method, value)); }
    catch (err) { if (err instanceof AuthError) return onAuthLost(); setMessage(errorText(err)); }
    finally { setBusy(false); }
  }

  const options = [
    ["container_type", "選容器種類（視為吃完）", "估算"],
    ["container_weight", "輸入容器重量", "估算"],
    ["ignore_container", "容器很輕，忽略", "估算"],
    ["eaten_g", "直接輸入吃掉的量", "手動"],
  ];

  return (
    <Sheet title="補記吃掉的量" onClose={onClose}>
      <p className="muted small">吃前 {Math.round(record.before_g)} g（含容器）・{record.food?.name || "未標記"}</p>
      <div className="stack-10">
        {options.map(([id, label, tag]) => (
          <label key={id} className={method === id ? "option on" : "option"}>
            <input type="radio" name="method" checked={method === id} onChange={() => setMethod(id)} />
            <span className="flex1">{label}</span>
            <span className="pill">{tag}</span>
          </label>
        ))}
      </div>
      {method === "container_type" && (
        <select className="input" value={typeId} onChange={(e) => setTypeId(e.target.value)} aria-label="容器種類">
          {types.map((t) => <option key={t.id} value={t.id}>{t.name}（約 {t.ref_weight_g} g）</option>)}
        </select>
      )}
      {(method === "container_weight" || method === "eaten_g") && (
        <input className="input" inputMode="decimal" placeholder={method === "eaten_g" ? "吃掉的量（g）" : "容器重量（g）"}
          value={grams} onChange={(e) => setGrams(e.target.value)} aria-label="公克數" />
      )}
      {message && <div className="error small">{message}</div>}
      <button className="btn btn-dark" disabled={busy} onClick={submit}>{busy ? "儲存中…" : "儲存補記"}</button>
    </Sheet>
  );
}
