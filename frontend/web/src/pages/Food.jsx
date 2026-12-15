import { useState } from "react";

const MODES = [
  { id: "scale", label: "食物秤" },
  { id: "photo", label: "拍照估算", future: true },
  { id: "search", label: "搜尋" },
];

export default function Food() {
  const [mode, setMode] = useState("scale");

  return (
    <>
      <header className="page-head">
        <h1 className="title">新增飲食</h1>
      </header>

      <div role="tablist" className="segmented">
        {MODES.map((m) => (
          <button
            key={m.id}
            role="tab"
            aria-selected={mode === m.id}
            className={mode === m.id ? "seg on" : "seg"}
            onClick={() => setMode(m.id)}
          >
            {m.label}
            {m.future && <span className="future-dot" aria-hidden="true" />}
          </button>
        ))}
      </div>

      {mode === "scale" && (
        <>
          <section className="card stack-12">
            <div className="row between center-y">
              <div className="muted small">食物秤・已去除容器重量</div>
              <span className="pill">開發中</span>
            </div>
            <div className="huge muted-num">— <span className="unit">g 淨重</span></div>
            <label htmlFor="q" className="muted small">這是什麼食物？</label>
            <input id="q" className="input" placeholder="例如：白飯" disabled />
          </section>
          <section className="card stack-10">
            <div className="muted small">依淨重計算</div>
            <div className="nutrients">
              {["熱量", "蛋白質", "碳水", "脂肪"].map((label) => (
                <div key={label}>
                  <div className="muted small">{label}</div>
                  <div className="num">—</div>
                </div>
              ))}
            </div>
            <div className="muted tiny">資料來源：衛福部食藥署 食品營養成分資料庫（整合中）</div>
          </section>
          <div className="placeholder">
            食物秤即時重量、食品選擇與營養計算由 H3 開發中，完成後即可直接在這裡記錄。
          </div>
        </>
      )}

      {mode === "photo" && (
        <section className="card stack-12 future">
          <div className="row between center-y">
            <div className="muted small">拍照估算</div>
            <span className="pill future-pill">未來功能</span>
          </div>
          <div className="photo-slot">餐點照片</div>
          <div className="notice warn small">
            規劃：以 AI 從照片估算餐點與熱量，結果標示為「估算」。目前不在 MVP 範圍。
          </div>
        </section>
      )}

      {mode === "search" && (
        <section className="card stack-12">
          <div className="row between center-y">
            <label htmlFor="s" className="muted small">搜尋食品（沒有秤重時，用參考份量計算）</label>
            <span className="pill">開發中</span>
          </div>
          <input id="s" className="input" placeholder="例如：茶葉蛋、無糖豆漿" disabled />
          <div className="muted small">食品資料庫整合中（H3）。</div>
        </section>
      )}

      <button className="btn btn-dark btn-lg" disabled>加入今日紀錄</button>
    </>
  );
}
