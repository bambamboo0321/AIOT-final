# SmartIntake Web App

Vite + React。正式網址預計為 `https://smartintake.bambamboo.xyz/app/`，規劃見 [`docs/plans/web-app.md`](../../docs/plans/web-app.md)。

## 本機開發（Mac）

需要兩個 Terminal：

```bash
# Terminal 1：FastAPI（http://127.0.0.1:8000）
cd backend/api
cp .env.example .env      # 第一次：填入值（不會進 git）
./dev.sh

# Terminal 2：前端（http://localhost:5173/app/）
cd frontend/web
npm install               # 第一次
npm run dev
```

Vite 會把 `/app/api/*` 轉給本機 FastAPI，所以登入 Callback 與 Cookie 都在 `localhost:5173` 同一個網域。

## 結構

| 檔案 | 用途 |
|---|---|
| `src/api.js` | 所有 API 呼叫；不處理使用者 ID（由 Session Cookie 決定） |
| `src/App.jsx` | 登入頁／已登入畫面 |
| `src/styles.css` | 暫時樣式，之後換成 canvas 設計稿 |
