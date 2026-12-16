import { useEffect, useState } from "react";
import { getMe, LOGIN_URL } from "./api.js";
import { DropIcon, BowlIcon, UserIcon } from "./icons.jsx";
import Today from "./pages/Today.jsx";
import Food from "./pages/Food.jsx";
import Profile from "./pages/Profile.jsx";

const TABS = [
  { id: "today", label: "今日", Icon: DropIcon },
  { id: "food", label: "飲食", Icon: BowlIcon },
  { id: "me", label: "我的", Icon: UserIcon },
];

function currentTab() {
  const id = window.location.hash.replace("#/", "");
  return TABS.some((t) => t.id === id) ? id : "today";
}

export default function App() {
  const [user, setUser] = useState(undefined); // undefined = loading, null = logged out
  const [error, setError] = useState("");
  const [tab, setTab] = useState(currentTab);
  const loginFailed = new URLSearchParams(window.location.search).has("login_error");

  useEffect(() => {
    getMe().then(setUser).catch(() => {
      setUser(null);
      setError("無法連線到 SmartIntake API");
    });
    const onHash = () => setTab(currentTab());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  if (user === undefined) {
    return <div className="screen center"><p className="muted">載入中…</p></div>;
  }

  if (!user) {
    return (
      <div className="screen center">
        <section className="card login">
          <div className="login-icon"><DropIcon size={32} /></div>
          <h1 className="title">SmartIntake</h1>
          <p className="muted">飲水與飲食紀錄</p>
          {loginFailed && <p className="error">登入失敗，請再試一次。</p>}
          {error && <p className="error">{error}</p>}
          <a className="btn btn-discord" href={LOGIN_URL}>用 Discord 登入</a>
        </section>
      </div>
    );
  }

  const onAuthLost = () => setUser(null);

  return (
    <div className="screen">
      <main className="content">
        {tab === "today" && <Today onAuthLost={onAuthLost} />}
        {tab === "food" && <Food onAuthLost={onAuthLost} />}
        {tab === "me" && <Profile user={user} onAuthLost={onAuthLost} onLogout={onAuthLost} />}
      </main>
      <nav className="tabbar">
        {TABS.map(({ id, label, Icon }) => (
          <a key={id} href={`#/${id}`} className={id === tab ? "tab active" : "tab"}>
            <Icon />
            {label}
          </a>
        ))}
      </nav>
    </div>
  );
}
