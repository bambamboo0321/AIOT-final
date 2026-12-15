const TZ = "Asia/Taipei";

export const ml = (n) => Math.round(n).toLocaleString("en-US");

export function todayLabel(date = new Date()) {
  const parts = new Intl.DateTimeFormat("zh-TW", {
    timeZone: TZ, month: "numeric", day: "numeric", weekday: "long",
  }).formatToParts(date);
  const get = (t) => parts.find((p) => p.type === t)?.value;
  return `${get("month")} 月 ${get("day")} 日 ${get("weekday")}`;
}

export function timeLabel(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "--:--";
  return new Intl.DateTimeFormat("zh-TW", {
    timeZone: TZ, hour: "2-digit", minute: "2-digit", hour12: false,
  }).format(d);
}
