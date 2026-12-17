import useLiveScales from "./useLiveScales.js";

// Display only (contracts/scale-live.md): no record is created from these readings.
export default function LiveScales() {
  const scales = useLiveScales();

  if (scales.length === 0) return null;

  return (
    <section className="card stack-12">
      <div className="row between baseline">
        <h2 className="h2">秤的即時狀態</h2>
        <span className="muted tiny">僅顯示，不會自動記錄</span>
      </div>
      {scales.map((s) => (
        <div key={s.device_id} className="live-row">
          <div className="col gap-4">
            <div className="small">{s.label}</div>
            <div className="muted tiny">
              {s.online ? s.state_label || "連線中" : "離線"}
              {s.owner_name && `・${s.owner_is_me ? "你" : s.owner_name}`}
            </div>
          </div>
          <div className={`live-weight${s.online ? "" : " off"}`}>
            {s.online && s.weight_g !== null ? Math.round(s.weight_g) : "—"}
            <span className="unit"> g</span>
            {s.online && s.stable && <span className="dot-stable" title="讀值穩定" />}
          </div>
        </div>
      ))}
    </section>
  );
}
