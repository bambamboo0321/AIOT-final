import { useEffect, useState } from "react";
import { AuthError, getProfile, logout, saveProfile } from "../api.js";
import { CameraIcon } from "../icons.jsx";
import { ml } from "../format.js";

const toInput = (v) => (v === null || v === undefined ? "" : String(v));
const toNumber = (v) => (v.trim() === "" ? null : Number(v));

export default function Profile({ user, onAuthLost, onLogout }) {
  const [profile, setProfile] = useState(null);
  const [form, setForm] = useState({ height: "", weight: "", goal: "" });
  const [status, setStatus] = useState(""); // "", "saving", "saved", or an error message

  useEffect(() => {
    getProfile()
      .then((p) => {
        setProfile(p);
        setForm({ height: toInput(p.height_cm), weight: toInput(p.weight_kg), goal: String(p.water_goal_ml) });
      })
      .catch((err) => (err instanceof AuthError ? onAuthLost() : setStatus("讀取資料失敗")));
  }, [onAuthLost]);

  const weight = toNumber(form.weight);
  const suggestion =
    weight && weight > 20 && weight <= 300
      ? { min: Math.round((weight * 30) / 50) * 50, max: Math.round((weight * 35) / 50) * 50 }
      : null;

  const set = (key) => (e) => {
    setForm({ ...form, [key]: e.target.value });
    setStatus("");
  };

  async function save() {
    const goal = Number(form.goal);
    if (!Number.isInteger(goal) || goal < 500 || goal > 5000) {
      setStatus("飲水目標請輸入 500～5000 之間的整數");
      return;
    }
    setStatus("saving");
    try {
      const p = await saveProfile({
        height_cm: toNumber(form.height),
        weight_kg: weight,
        water_goal_ml: goal,
      });
      setProfile(p);
      setStatus("saved");
    } catch (err) {
      if (err instanceof AuthError) return onAuthLost();
      setStatus("儲存失敗，請確認身高 50～250 cm、體重 20～300 kg");
    }
  }

  async function handleLogout() {
    await logout().catch(() => {});
    onLogout();
  }

  const initial = (user.display_name || "?").trim().charAt(0).toUpperCase();

  return (
    <>
      <header className="page-head">
        <h1 className="title">我的資料</h1>
      </header>

      <section className="card row gap-12 center-y account">
        {user.avatar_url ? (
          <img className="avatar" src={user.avatar_url} alt="" />
        ) : (
          <div className="avatar initial">{initial}</div>
        )}
        <div className="flex1">
          <div className="name">{user.display_name}</div>
          <div className="muted small">以 Discord 登入・與 Bot 共用同一份紀錄</div>
        </div>
        <button className="link-btn" onClick={handleLogout}>登出</button>
      </section>

      <section className="card stack-12">
        <h2 className="h2">基本資料</h2>
        <div className="grid2">
          <div className="col gap-4">
            <label htmlFor="h" className="muted small">身高（cm）</label>
            <input id="h" className="input" inputMode="decimal" value={form.height} onChange={set("height")} placeholder="例如 170" />
          </div>
          <div className="col gap-4">
            <label htmlFor="w" className="muted small">體重（kg）</label>
            <input id="w" className="input" inputMode="decimal" value={form.weight} onChange={set("weight")} placeholder="例如 62" />
          </div>
        </div>

        <div className="divider" />

        <div className="row between center-y">
          <div>
            <div>每日飲水目標</div>
            <div className="muted small">
              {profile?.goal_is_default ? "目前使用預設值，可自行設定" : "可手動設定，或依體重建議"}
            </div>
          </div>
          <div className="goal-input">
            <input
              aria-label="每日飲水目標（ml）"
              className="input input-num"
              inputMode="numeric"
              value={form.goal}
              onChange={set("goal")}
            />
            <span className="muted">ml</span>
          </div>
        </div>

        {suggestion && (
          <div className="suggest">
            <div>
              依體重建議 <b>{ml(suggestion.min)}～{ml(suggestion.max)} ml</b>
              <div className="muted tiny">體重 × 30～35 ml，一般成人估算；運動、流汗多時需增加，腎臟或心臟疾病請依醫師指示。</div>
            </div>
            <button className="btn btn-light btn-sm" onClick={() => { setForm({ ...form, goal: String(Math.round((suggestion.min + suggestion.max) / 100) * 50) }); setStatus(""); }}>
              套用
            </button>
          </div>
        )}

        <button className="btn btn-dark" disabled={status === "saving" || !profile} onClick={save}>
          {status === "saving" ? "儲存中…" : "儲存"}
        </button>
        {status === "saved" && <div className="ok small">已儲存，今天起的目標為 {ml(profile.water_goal_ml)} ml</div>}
        {status && status !== "saving" && status !== "saved" && <div className="error small">{status}</div>}
      </section>

      <section className="card stack-12 future">
        <div className="row between baseline">
          <h2 className="h2">InBody 紀錄</h2>
          <span className="pill future-pill">未來功能</span>
        </div>
        <button className="btn btn-dashed" disabled>
          <CameraIcon />
          拍攝 InBody 成績單
        </button>
        <div className="muted small">規劃：以 AI 讀取 InBody 成績單（體重、骨骼肌、體脂率、基礎代謝），逐項確認後儲存。</div>
      </section>
    </>
  );
}
