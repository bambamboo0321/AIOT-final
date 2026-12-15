import { useEffect, useRef, useState } from "react";
import { askAI, AuthError } from "./api.js";

const SUGGESTIONS = ["我今天喝夠了嗎？", "昨天喝了多少？", "過去 7 天平均每天喝多少？", "最近喝水的趨勢如何？"];

// Minimal, safe markdown for Agent replies (React nodes only, never HTML):
// **bold**, "> " quote lines, "- " / "* " bullets.
function inline(text, key) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") && part.length > 4
      ? <b key={`${key}-${i}`}>{part.slice(2, -2)}</b>
      : part
  );
}

function renderText(text) {
  return text.split("\n").map((line, i) => {
    if (/^>\s?/.test(line)) {
      return <div key={i} className="md-quote">{inline(line.replace(/^>\s?/, ""), i)}</div>;
    }
    if (/^[-*]\s+/.test(line)) {
      return <div key={i} className="md-li">• {inline(line.replace(/^[-*]\s+/, ""), i)}</div>;
    }
    return <div key={i}>{line ? inline(line, i) : "\u00a0"}</div>;
  });
}

export default function AskAI({ onClose, onAuthLost }) {
  const [messages, setMessages] = useState([]); // {role: "user"|"ai", text, failed?}
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const endRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy]);
  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  async function ask(question) {
    const q = question.trim();
    if (!q || busy) return;
    setInput("");
    setMessages((m) => [...m, { role: "user", text: q }]);
    setBusy(true);
    try {
      const res = await askAI(q);
      setMessages((m) => [...m, { role: "ai", text: res.answer, failed: !res.ok }]);
    } catch (err) {
      if (err instanceof AuthError) return onAuthLost();
      setMessages((m) => [...m, { role: "ai", text: err.message, failed: true }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <section className="sheet" role="dialog" aria-label="問 AI" onClick={(e) => e.stopPropagation()}>
        <div className="row between center-y">
          <h2 className="h2">問 AI</h2>
          <button className="link-btn" onClick={onClose}>關閉</button>
        </div>
        <p className="muted tiny">
          AI 只會查詢你自己的飲水紀錄（最近 30 天、已確認）。每個問題獨立回答，不記得前面的對話。
        </p>

        <div className="chat">
          {messages.length === 0 && (
            <div className="chips">
              {SUGGESTIONS.map((s) => (
                <button key={s} className="chip" onClick={() => ask(s)}>{s}</button>
              ))}
            </div>
          )}
          {messages.map((m, i) => (
            <div key={i} className={`bubble ${m.role}${m.failed ? " failed" : ""}`}>{m.role === "ai" ? renderText(m.text) : m.text}</div>
          ))}
          {busy && <div className="bubble ai muted">查詢中…（最多約 1 分鐘）</div>}
          <div ref={endRef} />
        </div>

        <form className="row gap-8" onSubmit={(e) => { e.preventDefault(); ask(input); }}>
          <input
            className="input flex1"
            value={input}
            maxLength={300}
            placeholder="問問你的飲水狀況…"
            onChange={(e) => setInput(e.target.value)}
            disabled={busy}
            aria-label="問題"
          />
          <button className="btn btn-dark" disabled={busy || !input.trim()}>送出</button>
        </form>
      </section>
    </div>
  );
}
