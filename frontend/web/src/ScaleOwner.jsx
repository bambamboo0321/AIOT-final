import { useCallback, useEffect, useState } from "react";
import { AuthError, getScaleStatus, switchScale } from "./api.js";

const WATER = { idle: "閒置", lifted: "拿起中", suspended: "暫停中" };

const newId = () =>
  (crypto.randomUUID ? crypto.randomUUID() : "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (c) =>
    (c ^ (crypto.getRandomValues(new Uint8Array(1))[0] & (15 >> (c / 4)))).toString(16)));

const ERRORS = {
  VERSION_CONFLICT: "剛剛有人換過秤，已更新狀態，請再確認一次。",
  NOT_A_MEMBER: "你還不是場域成員，請聯絡 pi 加入。",
  INVALID_ORIGIN: "請從 SmartIntake 網站操作。",
  TEMPORARILY_UNAVAILABLE: "系統暫時無法連線，請稍後再試。",
};

// "Who is using the scales" + 換成我. Hidden until H4 is deployed (status 404).
export default function ScaleOwner({ onAuthLost }) {
  const [snap, setSnap] = useState(undefined); // undefined loading, null = H4 not deployed
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    try {
      setSnap(await getScaleStatus());
    } catch (err) {
      if (err instanceof AuthError) return onAuthLost();
      if (err.message === "NOT_A_MEMBER") setSnap({ notMember: true });
    }
  }, [onAuthLost]);

  useEffect(() => {
    load();
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, [load]);

  async function takeOver() {
    setBusy(true);
    setMessage("");
    const requestId = newId(); // one UUID per decision; reused only for 503 retry
    for (let attempt = 0; attempt < 2; attempt += 1) {
      try {
        setSnap(await switchScale(requestId, snap.version));
        setMessage("已換成你。");
        break;
      } catch (err) {
        if (err instanceof AuthError) return onAuthLost();
        if (err.status === 503 && attempt === 0) {
          await new Promise((r) => setTimeout(r, 1000));
          continue;
        }
        setMessage(ERRORS[err.message] || "換人失敗，請重新整理後再試。");
        if (err.message === "VERSION_CONFLICT") await load();
        break;
      }
    }
    setBusy(false);
  }

  if (!snap) return null;
  if (snap.notMember) {
    return (
      <section className="card stack-10">
        <h2 className="h2">秤的使用者</h2>
        <div className="muted small">{ERRORS.NOT_A_MEMBER}</div>
      </section>
    );
  }

  const ownerLabel = snap.owner ? (snap.is_mine ? `${snap.owner.name}（你）` : snap.owner.name) : "沒有人";

  return (
    <section className="card stack-12">
      <div className="row between center-y">
        <div className="col gap-4">
          <h2 className="h2">秤的使用者</h2>
          <div className="small">
            目前：<b>{ownerLabel}</b>
            {snap.owner && <span className="muted">・水杯{WATER[snap.water_state]}</span>}
          </div>
        </div>
        {!snap.is_mine && (
          <button className="btn btn-dark btn-sm" disabled={busy} onClick={takeOver}>
            {busy ? "切換中…" : "換成我"}
          </button>
        )}
      </div>

      {snap.is_mine && !snap.ready && (
        <div className="notice warn small">請把你的杯子放上水杯杯墊，穩定後就會開始記錄。</div>
      )}
      {snap.my_water_state === "suspended" && (
        <div className="notice warn small">
          你有一次喝水量測暫停中。{snap.is_mine ? "放回杯子後會自動完成。" : "換回你、放回杯子後會自動完成。"}
        </div>
      )}
      {!snap.is_mine && snap.owner && (
        <div className="muted tiny">換成你之後，兩台秤（水杯、食物）都會記到你的帳號；{snap.owner.name} 正在進行的量測會暫停並通知他。</div>
      )}
      {message && <div className="small">{message}</div>}
    </section>
  );
}
