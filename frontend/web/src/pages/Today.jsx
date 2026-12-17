import { useCallback, useEffect, useState } from "react";
import { AuthError, getPending, getWaterToday, resolvePending } from "../api.js";
import { ChatIcon } from "../icons.jsx";
import AskAI from "../AskAI.jsx";
import LiveScales from "../LiveScales.jsx";
import ScaleOwner from "../ScaleOwner.jsx";
import { getFoodToday } from "../foodApi.js";
import { ml, timeLabel, todayLabel } from "../format.js";

const R = 46;
const C = 2 * Math.PI * R;

function Ring({ pct }) {
  const shown = Math.min(pct, 100);
  return (
    <svg width="112" height="112" viewBox="0 0 112 112" role="img" aria-label={`飲水進度 ${pct}%`}>
      <circle cx="56" cy="56" r={R} fill="none" stroke="#DCE7F7" strokeWidth="12" />
      <circle
        cx="56" cy="56" r={R} fill="none" stroke="var(--accent)" strokeWidth="12"
        strokeLinecap="round" strokeDasharray={`${(shown / 100) * C} ${C}`}
        transform="rotate(-90 56 56)"
        style={{ transition: "stroke-dasharray .6s ease" }}
      />
      <text x="56" y="62" textAnchor="middle" fontSize="20" fontWeight="700" fill="var(--text)">{pct}%</text>
    </svg>
  );
}

export default function Today({ onAuthLost }) {
  const [water, setWater] = useState(null);
  const [pending, setPending] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [askOpen, setAskOpen] = useState(false);
  const [food, setFood] = useState(null);

  const load = useCallback(async () => {
    try {
      const [w, p] = await Promise.all([getWaterToday(), getPending()]);
      setWater(w);
      setPending(p.records);
      getFoodToday().then(setFood).catch(() => setFood(null));
      setError("");
    } catch (err) {
      if (err instanceof AuthError) return onAuthLost();
      setError("讀取資料失敗，請稍後再試");
    }
  }, [onAuthLost]);

  useEffect(() => {
    load();
    const timer = setInterval(load, 15000); // pick up new cup events
    return () => clearInterval(timer);
  }, [load]);

  async function decide(id, action) {
    setBusy(true);
    try {
      await resolvePending(id, action);
      await load();
    } catch (err) {
      if (err instanceof AuthError) return onAuthLost();
      setError("處理失敗，請重新整理後再試");
    } finally {
      setBusy(false);
    }
  }

  const pct = water ? Math.round((water.consumed_ml / water.goal_ml) * 100) : 0;
  const event = pending[0];

  return (
    <>
      <header className="page-head">
        <div>
          <div className="muted small">{todayLabel()}</div>
          <h1 className="title">今日</h1>
        </div>
      </header>

      {error && <div className="notice error-box">{error}</div>}

      <section className="card stack">
        <div className="row gap-20">
          <Ring pct={pct} />
          <div className="col gap-4">
            <div className="muted small">今日飲水</div>
            <div className="big">
              {water ? ml(water.consumed_ml) : "—"} <span className="unit">ml</span>
            </div>
            <div className="muted small">
              {water
                ? water.remaining_ml > 0
                  ? `目標 ${ml(water.goal_ml)} ml・還差 ${ml(water.remaining_ml)} ml`
                  : `目標 ${ml(water.goal_ml)} ml・已達成`
                : "載入中…"}
            </div>
          </div>
        </div>

        {event && (
          <div className="notice warn stack-10">
            <div className="warn-text">
              杯墊偵測到杯子少了 {ml(Math.abs(event.amount_ml))} ml（{timeLabel(event.created_at)}），這次有喝水嗎？
            </div>
            <div className="row gap-8">
              <button className="btn btn-dark flex1" disabled={busy} onClick={() => decide(event.id, "confirm")}>
                有，記錄 {ml(Math.abs(event.amount_ml))} ml
              </button>
              <button className="btn btn-light flex1" disabled={busy} onClick={() => decide(event.id, "reject")}>
                不是喝水
              </button>
            </div>
          </div>
        )}

        {water && water.records.length > 0 && (
          <div className="list">
            {water.records.slice(0, 5).map((r) => (
              <div key={r.id} className="list-row">
                <span>{timeLabel(r.recorded_at)}・{r.source === "sensor" ? "杯墊" : "手動"}</span>
                <span className="muted">{ml(r.amount_ml)} ml</span>
              </div>
            ))}
          </div>
        )}
      </section>

      <ScaleOwner onAuthLost={onAuthLost} />
      <LiveScales />

      <section className="card stack-14">
        <div className="row between baseline">
          <h2 className="h2">今日飲食</h2>
          <a href="#/food" className="link">＋ 新增</a>
        </div>
        <div className="nutrients">
          {[["熱量", "kcal", "kcal"], ["蛋白質", "protein_g", "g"], ["碳水", "carb_g", "g"], ["脂肪", "fat_g", "g"]].map(([label, k, unit]) => (
            <div key={k}>
              <div className="muted small">{label}</div>
              <div className="num">{food ? Math.round(food.totals[k]) : "—"}</div>
              <div className="muted tiny">{unit}</div>
            </div>
          ))}
        </div>
        {food?.totals.partial && <div className="muted tiny">部分營養素缺值，合計不完整。</div>}
        {food && (food.open.length > 0 || food.incomplete.length > 0 || food.untagged.length > 0) && (
          <a href="#/food" className="notice warn small">
            {[food.open.length && `${food.open.length} 筆還沒記吃完`, food.incomplete.length && `${food.incomplete.length} 筆待補記`, food.untagged.length && `${food.untagged.length} 筆未標記`].filter(Boolean).join("・")} →
          </a>
        )}
        {food && food.records.filter((r) => r.status === "complete").slice(-3).map((r) => (
          <div key={r.id} className="list-row">
            <span>{timeLabel(r.before_at)}・{r.food?.name || "未標記"}</span>
            <span className="muted">{r.nutrients?.kcal != null ? `${Math.round(r.nutrients.kcal)} kcal` : `${Math.round(r.eaten_g ?? 0)} g`}</span>
          </div>
        ))}
        {food && food.records.length === 0 && <div className="muted small">今天還沒有飲食紀錄。到「飲食」用食物秤記錄。</div>}
      </section>

      <button className="ask-ai" onClick={() => setAskOpen(true)}>
        <ChatIcon />
        <span>問 AI：「我今天喝夠了嗎？」</span>
      </button>

      {askOpen && <AskAI onClose={() => setAskOpen(false)} onAuthLost={onAuthLost} />}
    </>
  );
}
