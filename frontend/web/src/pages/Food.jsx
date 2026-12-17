import { useCallback, useEffect, useState } from "react";
import { AuthError } from "../api.js";
import ScaleOwner from "../ScaleOwner.jsx";
import useLiveScales from "../useLiveScales.js";
import { CompleteSheet, TagSheet } from "../FoodSheets.jsx";
import {
  BASIS, SOURCE, cancelRecord, errorText, getFoodToday, recordAfter, recordBefore, untagFood,
} from "../foodApi.js";
import { timeLabel } from "../format.js";

const g = (n) => (n === null || n === undefined ? "—" : `${Math.round(n)} g`);
const kcal = (r) => (r.nutrients?.kcal === null || r.nutrients?.kcal === undefined ? null : Math.round(r.nutrients.kcal));
const dayLabel = (iso) => (iso ? `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}` : "");

export default function Food({ onAuthLost }) {
  const scales = useLiveScales();
  const food = scales.find((s) => s.kind === "food");
  const [today, setToday] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null); // {text, ok}
  const [tagging, setTagging] = useState(null);
  const [completing, setCompleting] = useState(null);

  const load = useCallback(async () => {
    try { setToday(await getFoodToday()); }
    catch (err) {
      if (err instanceof AuthError) return onAuthLost();
      setMessage({ text: errorText(err) });
    }
  }, [onAuthLost]);

  useEffect(() => { load(); }, [load]);

  async function act(fn, { tagAfter = false, done } = {}) {
    setBusy(true); setMessage(null);
    try {
      const rec = await fn();
      if (done) setMessage({ text: done(rec), ok: true });
      if (tagAfter && rec && !rec.food) setTagging(rec);
      await load();
    } catch (err) {
      if (err instanceof AuthError) return onAuthLost();
      setMessage({ text: errorText(err) });
    } finally { setBusy(false); }
  }

  const onSaved = async () => { setTagging(null); setCompleting(null); setMessage(null); await load(); };
  const remove = (r) => {
    if (window.confirm(`刪除 ${timeLabel(r.before_at)} 這筆紀錄？（記錯了才刪）`)) act(() => cancelRecord(r.id));
  };

  const untag = (r) => {
    if (window.confirm(`取消「${r.food?.name || "這筆"}」的標記？熱量會改成未標記。`)) {
      act(() => untagFood(r.id), { done: () => "已取消標記。" });
    }
  };

  // web-food-ui.md 2.1: only the bound user can record, and only on a stable live reading.
  const isOwner = Boolean(food?.owner_is_me);
  const scaleReady = Boolean(food?.online && food.weight_g !== null);
  const canRecord = isOwner && scaleReady && Boolean(food?.stable);
  const blockReason = !food || !food.online ? "食物秤離線，暫時不能記錄。"
    : !isOwner ? `目前是${food.owner_name ? `「${food.owner_name}」` : "沒有人"}在用秤，先按上方「換成我」才能記錄。`
    : !food.stable ? "等待讀值穩定…"
    : null;

  const open = today?.open || [];
  const incomplete = today?.incomplete || [];
  const untaggedIds = new Set((today?.untagged || []).map((r) => r.id));
  const done = (today?.records || []).filter((r) => r.status === "complete");
  const t = today?.totals;

  return (
    <>
      <header className="page-head"><h1 className="title">飲食</h1></header>

      <ScaleOwner onAuthLost={onAuthLost} />

      <section className="card stack-12">
        <div className="row between center-y">
          <div className="muted small">食物秤・含容器的重量</div>
          <span className="muted tiny">{food ? (food.online ? food.state_label || "連線中" : "離線") : "沒有讀值"}</span>
        </div>
        <div className={`huge${food?.online && food.weight_g !== null ? "" : " muted-num"}`}>
          {food?.online && food.weight_g !== null ? Math.round(food.weight_g) : "—"} <span className="unit">g</span>
          {food?.online && food.stable && <span className="dot-stable" title="讀值穩定" />}
        </div>
        <button className="btn btn-dark btn-lg" disabled={busy || !canRecord}
          onClick={() => act(recordBefore, { tagAfter: true, done: (r) => `已記錄吃前 ${g(r.before_g)}。` })}>
          記錄吃前重量
        </button>
        {blockReason
          ? <div className="small notice warn">{blockReason}</div>
          : <div className="muted tiny">食物連容器放上秤、數字穩定後再按。重量由系統讀取秤上的穩定值，不用自己輸入。</div>}
        {message && <div className={`small notice ${message.ok ? "ok-box" : "warn"}`}>{message.text}</div>}
      </section>

      {open.length > 0 && (
        <section className="card stack-12">
          <h2 className="h2">吃完了嗎？</h2>
          {open.map((r) => (
            <div key={r.id} className="food-row">
              <div className="col gap-4 flex1">
                <div className="small"><b>{r.food?.name || "未標記"}</b></div>
                <div className="muted tiny">{timeLabel(r.before_at)} 吃前 {g(r.before_g)}・{timeLabel(r.deadline_at)} 前要記吃完</div>
              </div>
              <div className="col gap-4">
                <button className="btn btn-dark btn-sm" disabled={busy || !canRecord} title={blockReason || undefined}
                  onClick={() => act(() => recordAfter(r.id), { done: (x) => `吃掉 ${g(x.eaten_g)}${kcal(x) !== null ? `・約 ${kcal(x)} kcal` : ""}。` })}>
                  記錄吃完
                </button>
                <div className="row gap-8">
                  {!r.food && <button className="link-btn tiny" onClick={() => setTagging(r)}>標記</button>}
                  {r.food && <button className="link-btn tiny" disabled={busy} onClick={() => untag(r)}>取消標記</button>}
                  <button className="link-btn tiny" onClick={() => remove(r)}>刪除</button>
                </div>
              </div>
            </div>
          ))}
          <div className="muted tiny">吃完把容器（含剩下的）放回秤上，數字穩定後再按。</div>
        </section>
      )}

      {incomplete.length > 0 && (
        <section className="card stack-12">
          <h2 className="h2">待補記</h2>
          <div className="muted tiny">超過隔天 04:00 沒有記吃完，不會算進熱量。</div>
          {incomplete.map((r) => (
            <div key={r.id} className="food-row">
              <div className="col gap-4 flex1">
                <div className="small"><b>{r.food?.name || "未標記"}</b></div>
                <div className="muted tiny">{dayLabel(r.local_date)} {timeLabel(r.before_at)}・吃前 {g(r.before_g)}</div>
              </div>
              <div className="row gap-8">
                <button className="btn btn-light btn-sm" onClick={() => setCompleting(r)}>補記</button>
                {r.food && <button className="link-btn tiny" disabled={busy} onClick={() => untag(r)}>取消標記</button>}
                <button className="link-btn tiny" onClick={() => remove(r)}>刪除</button>
              </div>
            </div>
          ))}
        </section>
      )}

      <section className="card stack-12">
        <div className="row between baseline">
          <h2 className="h2">今天</h2>
          {t?.partial && <span className="pill warn-pill">合計不完整</span>}
        </div>
        <div className="nutrients">
          {[["熱量", "kcal", "kcal"], ["蛋白質", "protein_g", "g"], ["碳水", "carb_g", "g"], ["脂肪", "fat_g", "g"]].map(([label, k, unit]) => (
            <div key={k}><div className="muted small">{label}</div><div className="num">{t ? Math.round(t[k]) : "—"}</div><div className="muted tiny">{unit}</div></div>
          ))}
        </div>
        {done.length === 0 && <div className="muted small">今天還沒有完成的紀錄。</div>}
        {done.map((r) => (
          <div key={r.id} className="food-row">
            <div className="col gap-4 flex1">
              <div className="small">
                <b>{r.food?.name || "未標記"}</b>{" "}
                {r.food && <span className="pill">{SOURCE[r.food.nutrition_source] || r.food.nutrition_source}</span>}{" "}
                {r.eaten_basis && r.eaten_basis !== "scale" && <span className="pill">{BASIS[r.eaten_basis]}</span>}
              </div>
              <div className="muted tiny">{timeLabel(r.before_at)}・吃掉 {g(r.eaten_g)}{kcal(r) !== null ? `・${kcal(r)} kcal` : ""}</div>
            </div>
            <div className="row gap-8">
              {untaggedIds.has(r.id) && <button className="btn btn-light btn-sm" onClick={() => setTagging(r)}>標記</button>}
              {!untaggedIds.has(r.id) && <button className="link-btn tiny" onClick={() => setTagging(r)}>改</button>}
              {r.food && <button className="link-btn tiny" disabled={busy} onClick={() => untag(r)}>取消標記</button>}
              <button className="link-btn tiny" onClick={() => remove(r)}>刪除</button>
            </div>
          </div>
        ))}
      </section>

      <section className="card stack-12 future">
        <div className="row between center-y">
          <div className="muted small">拍照估算</div>
          <span className="pill future-pill">未來功能</span>
        </div>
        <div className="muted small">規劃：以 AI 從照片估算餐點與熱量，結果標示為「估算」。目前不在 MVP 範圍。</div>
      </section>

      {tagging && <TagSheet record={tagging} onClose={() => { setTagging(null); load(); }} onSaved={onSaved} onAuthLost={onAuthLost} />}
      {completing && <CompleteSheet record={completing} onClose={() => setCompleting(null)} onSaved={onSaved} onAuthLost={onAuthLost} />}
    </>
  );
}
