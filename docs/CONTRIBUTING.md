# SmartIntake — GitHub 團隊協作規範

## 原則

採用 **單一 Monorepo + 短期 Feature Branch + Pull Request**。不在三人的電腦間直接傳遞「最新版程式」；GitHub PR 與 Issues 是規格、異動與驗收的單一協作紀錄。

## 工作範圍

- **A**：`hardware/`，與 B 共同審查 Sensor Event Contract。
- **B**：`backend/`、`database/`、`agent/`；與 C 共同審查 Agent Tools。
- **C**：`integrations/`、`frontend/`；與 A/B 確認人機互動與 Session。
- **共用**：`contracts/`、`DESIGN.md`、`docs/`、`experiments/`，修改時通知受影響成員。

## Git 工作流程

1. 以 `main` 最新版本建立功能分支，例如 `feat/hx711-reading`、`feat/food-schema`、`feat/n8n-webhook`。
2. 每個 Issue 對應一個明確交付；避免同時改多個不相干模組。
3. 提交前執行相關測試，檢查 `git diff`、Secrets、個資與大型輸出資料。
4. 發 PR，填寫目的、改動範圍、驗證步驟、影響的 Contract／DB migration、風險與回復方法。
5. 至少由**一位受影響的組員** review；涉及 Contract 的 PR 必須獲對接方確認。
6. 檢查通過後合併 `main`；不直接 force push。
7. 若暫未設定 Branch Protection，仍應自律遵守上述流程。

## PR Checklist

- [ ] 內容限於本次 Issue／功能。
- [ ] 相關單元／模擬測試通過，或已說明無法測試原因。
- [ ] API／資料格式若有變更，已更新 `contracts/`、測試及範例。
- [ ] Database schema 若有變更，已提供 migration 與向後相容性處理。
- [ ] n8n Workflow JSON 可匯入，且不含 Credentials／Token／個資。
- [ ] README／DESIGN.md 已更新已實作範圍。
- [ ] 沒有提交 `.env`、私鑰、Supabase service-role key、LINE／Discord Bot Token、真實健康紀錄。

## API 變更與溝通

- Contract 草案在 `contracts/`；**草案欄位是設計建議，不可視為已部署的 API**。
- Breaking change：先提出 Issue／PR → 對接方同意 → 修改 Schema／Contract → 同步 Mock 測試 → 合併程式。
- 無法當天完成，於 Issue 留下具體阻塞、預計介面與替代 Mock。
- 每週整合檢查：主分支可啟動、API 契約對齊、重大風險與下一個里程碑。

## Deployment / Safety

樹莓派現有 n8n 不能因 GitHub 改版而被自動覆寫。部署配置、n8n 匯出 JSON 與 credentials 分離；先備份，再變更。所有金鑰使用環境變數／部署平台 Secret 管理，不放 GitHub。

## Suggested Commit Style

`feat(hardware): add HX711 stable-weight reader`  
`feat(api): implement hydration history tool`  
`docs(contracts): clarify session attribution`  
`test(agent): add authorization scenarios`
