---
title: SSO 開發交接
status: descriptive
owner: integration.platform
audience:
  - Process Flow 開發者
  - 公司內部 TSSO 串接人員
  - 後續開發 session
last_verified: 2026-12-01
last_verified_commit: 2cdfba3f
source_of_truth:
  - AGENTS.md
  - apps/api/README.md
  - apps/api/src/process_flow_api/identity/provider.py
  - apps/api/src/process_flow_api/identity/service.py
  - scripts/mock_oidc_server.py
---

# SSO 開發交接

Process Flow 採外部優先開發。FastAPI 已提供可替換的身分介面，Viewer 可透過同一組 API 顯示登入狀態。管理介面、資料可見性和操作權限可先用合成帳號在外部開發。公司 TSSO 串接留在內部，目標是將公司專屬邏輯集中到單一後端 adapter 檔案，搭配內部部署設定，讓後續外部版本可以沿用該檔案。

## 在本機跑假 SSO

先完成 [本機環境設定](../operations/local-development.md)。如果 venv 已經有本專案的其他 Python packages，從 repo 根目錄重裝 API 以取得 OIDC adapter 的相依套件。

```bash
venv/bin/python -m pip install -e 'apps/api[test]'
```

Viewer 和業務 API 一律要求登入。本機未設定認證環境變數時，API 預設用 `oidc-dev`，假 SSO 綁定 `127.0.0.1:9000`，API origin 為 `http://localhost:8000`，Viewer origin 為 `http://localhost:3000`。環境變數可調整這些位址或指定公司 adapter。

在 repo 根目錄開三個終端機，每個終端機執行一行。首次啟動 Viewer 時，先在 `apps/viewer` 執行 `npm ci`。

```bash
bash scripts/run_local_sso.sh mock
bash scripts/run_local_sso.sh api
bash scripts/run_local_sso.sh viewer
```

也可個別啟動這三個服務。第一行啟動假 SSO 並登記預設回呼 `http://localhost:8000/api/auth/callback`。第二行啟動 API。第三行從 `apps/viewer` 啟動 Viewer。

```bash
venv/bin/python scripts/mock_oidc_server.py
venv/bin/uvicorn process_flow_api.main:app --host 127.0.0.1 --port 8000 --no-access-log
cd apps/viewer && npm run dev -- --hostname localhost -p 3000
```

打開 [本機 Viewer](http://localhost:3000)，點 **Sign in** 前往假 SSO。可以用 `alice`、`bob` 或 `casey` 登入，三個內建測試帳號的密碼都是 `process-flow-test`。選 **Create a test account** 可註冊自己的測試帳號，註冊完成會直接登入並回到原頁。首頁顯示目前帳號，按 **Sign out** 可切換帳號。用 `curl -i http://localhost:8000/api/bootstrap` 可另外確認匿名請求收到 `401`。

假 SSO 將帳號存到 `.data/mock-oidc-accounts.sqlite3`。使用 `run_local_sso.sh api` 時，應用資料預設存到獨立的 `.data/process-flow-auth-dev.sqlite3`。每個帳號登入時都有自己的 `userId`，只要保留帳號資料庫和相同的 issuer，重啟後 ID 也相同。帳號使用合成資料。後續的角色和 flow 權限由 Process Flow 根據 `userId` 管理。

可用無痕視窗確認 Viewer 顯示登入頁。要檢查 API，執行 `curl -i http://localhost:8000/api/auth/me`，未登入應收到 `401`。舊設定 `PROCESS_FLOW_AUTH_MODE=off` 會使 API 啟動失敗，更新後請移除該設定並重啟 API。

需要更換 port 時，在三個終端機設定相同的 `PROCESS_FLOW_SSO_DEV_API_PORT`、`PROCESS_FLOW_SSO_DEV_VIEWER_PORT` 或 `PROCESS_FLOW_SSO_DEV_MOCK_PORT`。啟動指令會同步產生 API URL、Viewer origin 和假 SSO 回呼。預設 issuer 為 `http://127.0.0.1:9000`，Viewer 和 API 均使用 `localhost`。

## 公司內部 adapter

內部部署將 adapter 放在 API Python 環境可 import 的 module，例如 `company_auth.tsso_provider`，由該檔案匯出 `create_provider()`。設定 `PROCESS_FLOW_AUTH_MODE=adapter`、`PROCESS_FLOW_AUTH_ADAPTER=company_auth.tsso_provider`、`PROCESS_FLOW_AUTH_API_ORIGIN` 和 `PROCESS_FLOW_AUTH_VIEWER_ORIGIN`。兩個 origin 使用 HTTPS。Viewer 的 API base URL 設為瀏覽器能連到的 API 位址，cookie session 的 Viewer 與 API 須同站，亦可部署在同一 origin。跨 origin 的瀏覽器 API 請求只允許指定的 Viewer origin。

| `PROCESS_FLOW_AUTH_FLOW` | adapter 方法 | 部署行為 |
| --- | --- | --- |
| `session`（預設） | `begin_login()`、`complete_login()` | `begin_login()` 回傳 IdP 登入 URL。`complete_login()` 驗證 IdP 回應與交接參數，回傳 `VerifiedIdentity`。FastAPI 建立八小時的 app session，Viewer 可登出。 |
| `request` | `authenticate_request()` | 驗證每次請求帶來的公司憑證或可信閘道身分，再回傳 `VerifiedIdentity`。瀏覽器的登入和登出由公司入口負責，部署需讓 Viewer API 請求自動攜帶可驗證的身分。 |

`VerifiedIdentity` 提供穩定的 `issuer`、`subject`，以及選填的 `display_name`。API 用 issuer 和 subject 的組合衍生應用的 `user_id`，`get_current_user(request)` 可供後續權限檢查使用。接入前要確認 issuer 和 subject 的穩定性，尤其是改名、換信箱、切換 IdP 或重新註冊應用時。request 模式的 adapter 須以公司指定方式驗證請求，若接收閘道標頭，部署須限制 API 後端只能經過信任的閘道，並由閘道清除外部傳入的身分標頭。若請求使用瀏覽器自動附送的憑證，內部入口也須處理沒有 `Origin` 的跨站請求。

session 模式的 callback 固定為 `<API origin>/api/auth/callback`，預設接收 `GET`，可用 `PROCESS_FLOW_AUTH_CALLBACK_METHOD=POST` 改為接收表單回呼。核心將單次登入交易綁定瀏覽器並提供預期的 `state`、`nonce` 與 PKCE 參數。adapter 負責驗證協定等價的欄位和憑證，並將預期的驗證失敗回報為 `IdentityProviderError`。app session 模式的 **Sign out** 清除本應用 session，公司登出與撤銷機制待確認。session 和登入交易目前存在單一 API process 的記憶體，重啟會要求重新登入。部署的 access log 須避開 callback query string，避免記下授權碼。

業務 API（含 dashboard、fixtures、預覽和匯出）一律要求登入。所有已登入帳號目前沿用同一套既有操作與資料可見性，角色、逐 flow 權限與草稿歸屬規則仍待定義。就緒檢查 `/api/health` 可匿名呼叫。開發模式的 API 僅接受來自 loopback 且 Host 為 loopback 的請求。

Viewer 使用 `GET /api/auth/me` 取得 `userId`、`displayName` 和 `canSignOut`。匿名請求會收到 `401`。登入前可以存取 `GET /api/auth/login` 和 session 模式的回呼。`GET /api/auth/login` 接受選填的 `returnTo`，值必須是 Viewer 站內路徑。session 模式的 `POST /api/auth/logout` 要求登入，成功時回傳 `204` 並撤銷該 app session。

## 外部開發與內部串接

1. **外部開發應用層。** 用穩定的合成使用者 ID 測試管理介面、角色和 flow 授權。測試身分提供者在開發和測試環境使用，正式部署使用實際的公司身分來源。
2. **內部對接 TSSO。** 由內部模型依公司文件完成 adapter，例如 `tsso_provider.py`。實際工作可能包括登入回呼、驗證公司 API token，或接收受信任閘道提供的身分。程式修改集中一檔是目標，應用註冊、回呼路由、公司閘道及 SDK 等條件待內部確認。
3. **內部驗證與後續更新。** 將 adapter、機密與環境設定維護在內部部署中，避免被外部新版覆蓋。第一次以實際測試帳號驗證登入、登出、有權限操作與越權拒絕。後續匯入新版時沿用相同介面，重新驗證部署與權限行為。

應用權限和資料擁有權以穩定的 `user_id` 關聯。如果公司允許自建 session，可在驗證 TSSO 身分後由 FastAPI 建立應用 session，後續將有效 session 對應回 `user_id`。如果公司要求 API 驗證 TSSO token，也採用同一個應用身分輸出。權限資料表保存使用者、角色與資源的關聯，外部憑證和 session 屬於登入層。

## 應用層先做的範圍

- **管理介面。** 先討論由誰管理、如何設定帳號或群組可見的 flow，以及哪些角色可以執行編輯、刪除、預覽或匯出。逐使用者分配、群組分配、角色與資料歸屬如何組合，以及未設定權限時的行為，都留待使用者確認。
- **後端執行規則。** 前端依權限顯示內容與操作。FastAPI 依同一套規則檢查列表、直接讀取及各操作，並檢查會間接回傳資料的入口，包括 bootstrap、預覽、匯出和共用欄位審查。
- **用合成帳號驗證。** 準備管理者與一般使用者的案例，涵蓋授予及撤銷 flow 存取、列表結果、直接取得指定 flow 和執行操作。草稿的既有 `user` 由前端填寫，啟用資料歸屬前需確認舊資料對應正式帳號的方式。 [現行草稿 API](../../apps/api/src/process_flow_api/main.py)

應用層可先設計與測試，TSSO 調查用於確認認證介面和內部部署方式。

## 公司內部待查

優先確認前兩項，它們決定應用如何取得身分以及用什麼值綁定權限。

1. **接入方式與信任邊界。** 新的內部 Web 應用使用 OIDC、SAML、CAS、指定 SDK，還是公司閘道？瀏覽器呼叫 API 時，FastAPI 要如何取得並驗證身分？
2. **穩定的使用者 ID。** 哪個已驗證欄位可用來識別同一位使用者？改名、換 email 或轉部門是否改變，帳號識別碼是否可能重新分配？
   - TSSO 登入時能否取得同一位使用者的公司帳號名稱（同事平常用來辨識彼此的名稱）和顯示姓名？兩者分別來自哪個欄位？
   - Process Flow 可否將這些名稱與穩定的 `user_id` 一起存入應用資料庫，供管理者搜尋使用者並設定 flow 權限？名稱變更後應如何更新？
3. **群組與應用角色。** 誰可以登入應用是否由公司群組限制？系統能取得群組資訊嗎？Flow 可見性、編輯與管理角色可由 Process Flow 自己管理嗎？
4. **Session 與撤銷。** 應用可以建立自己的 session 嗎？公司登出、停權或移除群組後，應用內的存取權要多久失效？
5. **註冊、部署與測試。** 是否有標準串接文件、範例、指定 SDK、測試環境及測試帳號？如何申請應用註冊？正式部署是否需要指定回呼路徑、網域、公司閘道或額外元件？
6. **既有資料。** 若內部已有 flow 或草稿，舊擁有者欄位如何對應正式使用者？無法對應的資料由誰處理？

外部只記錄公司允許分享的結論，例如「由後端接入」、「可建立應用 session」或「角色由應用管理」。內部文件、網址、憑證、實際 token、帳號、群組名稱及資料留在公司內。如果連協定名稱也屬於機密，外部開發繼續使用合成身分，由內部完成實際對接。
