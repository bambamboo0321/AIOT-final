import { useEffect, useState } from "react";
import { getScales, SCALES_STREAM_URL } from "./api.js";

// Live scale readings (display only, contracts/scale-live.md). SSE with polling fallback.
export default function useLiveScales() {
  const [scales, setScales] = useState([]);

  useEffect(() => {
    let source;
    let poll;
    const apply = (data) => setScales(data.scales || []);
    const startPolling = () => {
      if (poll) return;
      const tick = () => getScales().then(apply).catch(() => {});
      tick();
      poll = setInterval(tick, 3000);
    };
    if ("EventSource" in window) {
      source = new EventSource(SCALES_STREAM_URL);
      source.onmessage = (e) => {
        try { apply(JSON.parse(e.data)); } catch { /* ignore */ }
      };
      let errors = 0;
      source.onerror = () => {
        errors += 1;
        if (errors >= 3) { source.close(); startPolling(); }
      };
      source.onopen = () => { errors = 0; };
    } else {
      startPolling();
    }
    return () => { source?.close(); clearInterval(poll); };
  }, []);

  return scales;
}
