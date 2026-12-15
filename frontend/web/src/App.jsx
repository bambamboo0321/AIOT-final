import { useEffect, useState } from "react";
import { getMe, logout, LOGIN_URL } from "./api.js";

export default function App() {
  const [user, setUser] = useState(undefined); // undefined = loading, null = logged out
  const [error, setError] = useState("");
  const loginFailed = new URLSearchParams(window.location.search).has("login_error");

  useEffect(() => {
    getMe().then(setUser).catch(() => {
      setUser(null);
      setError("無法連線到 SmartIntake API");
    });
  }, []);

  async function handleLogout() {
    await logout();
    setUser(null);
  }

  if (user === undefined) {
    return <main className="center"><p className="muted">載入中…</p></main>;
  }

  if (!user) {
    return (
      <main className="center">
        <div className="card">
          <h1>SmartIntake</h1>
          <p className="muted">飲水與飲食紀錄</p>
          {loginFailed && <p className="error">登入失敗，請再試一次。</p>}
          {error && <p className="error">{error}</p>}
          <a className="button" href={LOGIN_URL}>用 Discord 登入</a>
        </div>
      </main>
    );
  }

  return (
    <main className="center">
      <div className="card">
        {user.avatar_url && <img className="avatar" src={user.avatar_url} alt="" />}
        <h1>你好，{user.display_name}</h1>
        <p className="muted">已登入（Discord ID 末四碼 {user.discord_user_id.slice(-4)}）</p>
        <button className="button secondary" onClick={handleLogout}>登出</button>
      </div>
    </main>
  );
}
