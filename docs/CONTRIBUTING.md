# SmartIntake — GitHub 團隊協作規範

## 原則

採用 **單一 Monorepo + 短期 Feature Branch + Pull Request**。不在三人的電腦間直接傳遞「最新版程式」；GitHub PR 與 Issues 是規格、異動與驗收的單一協作紀錄。

## 工作範圍

人員以 Pi Linux 帳號稱呼（`pi`、`pi-an`、`pi-57`），A／B 只指硬體（A = 水秤、B = 食物秤）。目前分工見 [`docs/team/README.md`](team/README.md)。早期的「A／B／C 成員分工」已停用。

- **共用**：`contracts/`、`DESIGN.md`、`docs/`、`experiments/`，修改時通知受影響成員。

## Git 工作流程

1. 以 `main` 最新版本建立功能分支，例如 `feat/h3-second-scale`、`feat/h4-user-switch`、`feat/web-app`。
2. 每個 Issue 對應一個明確交付；避免同時改多個不相干模組。
3. 提交前執行相關測試，檢查 `git diff`、Secrets、個資與大型輸出資料。
4. 發 PR，填寫目的、改動範圍、驗證步驟、影響的 Contract／DB migration、風險與回復方法。
5. 至少由**一位受影響的組員** review；涉及 Contract 的 PR 必須獲對接方確認。
6. 檢查通過後合併 `main`；不直接 force push。
7. 若暫未設定 Branch Protection，仍應自律遵守上述流程。

### 例外：狀態檔直接進 `main`

`docs/status/<帳號>.md` 每人只改自己的檔案，**可以直接 commit 到 `main`，不需要 PR**。改到共用的東西（schema、contract、Nginx、Docker、n8n、Pi 服務）時，務必同時更新自己的狀態檔。

開工前執行 `scripts/team-status.sh`，查看其他人的狀態、各 branch 動態與 `main` 的新變更。詳見 [`docs/status/README.md`](status/README.md)。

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
