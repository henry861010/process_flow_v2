---
title: SSO 開發交接
status: descriptive
owner: integration.platform
audience:
  - Process Flow 開發者
  - 公司內部 TSSO 串接人員
  - 後續開發 session
last_verified: 2026-12-02
last_verified_commit: f491a88d
source_of_truth:
  - AGENTS.md
  - apps/api/README.md
  - apps/api/src/process_flow_api/identity/provider.py
  - apps/api/src/process_flow_api/identity/service.py
  - scripts/mock_oidc_server.py
---

# SSO 開發交接

Process Flow 採外部優先開發。FastAPI 已提供可替換的身分介面，Viewer 可透過同一組 API 顯示登入狀態。管理介面、資料可見性和操作權限可先用合成帳號在外部開發。公司 TSSO 串接留在內部，目標是將公司專屬邏輯集中到單一後端 adapter 檔案，搭配內部部署設定，讓後續外部版本可以沿用該檔案。

## TSSO 調查結論與本階段範圍（2026-12-02）

依內部調查，Process Flow 採用 OIDC Authorization Code Flow 與應用 session。以下是外部開發可採用的架構結論。正式 client 的相容性仍待內部實測。

| 項目 | 共同開發依據 |
| --- | --- |
| 登入與驗證 | 瀏覽器導向公司 IdP，IdP 將授權碼送回 FastAPI。內部 adapter 以 confidential client 的 `client_id` 和 `client_secret` 在後端換取 token，依受信任的 IdP 設定取得公鑰，驗證 ID token 的 RS256 簽章、`iss`、`aud`（本應用 client ID）與 `exp`。單次登入交易另須核對 `state`、`nonce` 並使用 PKCE，正式 client 的實測項目見下方。 |
| 身分與名稱 | 權限與資料歸屬一律綁定後端由已驗證的 `iss` 和 `sub` 衍生的 `user_id`。ID token 的 `preferred_username` 是同事辨識彼此的公司帳號，可作為管理介面的搜尋或顯示資料。真實姓名是另一個欄位，來源待確認，`display_name` 可以為空。 |
| Session 與登出 | 公司允許 FastAPI 自建 session。登入後的 API 請求用應用 session 辨識使用者。應用登出會撤銷該 session。IdP 的 SSO cookie 仍可能有效，下次登入可能免輸密碼。依目前模式，IdP 停權後，既有應用 session 仍可能有效直到到期。 |
| 授權與群組 | 通過 TSSO 即有已驗證的身分。Process Flow 自管角色與逐 flow 授權，目標是預設拒絕，並在每次業務請求依當下的應用權限判斷。第一版須能搜尋尚未登入過的同事並預先授權。外部開發使用合成人員名單，正式人員來源待內部確認。群組描述成員在公司的 function、department 或 section；依調查，群組資料來自內部目錄，TSSO token 不含群組。本階段暫緩群組處理。 |

**目前實作。** FastAPI 依穩定的 `user_id` 檢查逐 flow 的讀取、修改、成員管理、預覽及匯出。內部 adapter 應在 `VerifiedIdentity.preferred_username` 傳入已驗證的公司帳號。若缺少帳號，仍可登入，但建立、另存和發布新 flow 時會收到明確錯誤。

## 群組與組織歸屬調查（供後續開發）

群組表示成員在公司的組織歸屬，例如 function、department、section。這次調查涵蓋組織資料本身，也記錄了內部既有系統如何利用它推導角色。本階段 Process Flow 先做逐人授權。等產品需要顯示組織或按組織授權時，再依下列資料決定採用範圍。

### 資料來源與三種表示方式

TSSO 的 ID token 提供公司帳號 `preferred_username`。登入完成後，內部後端可用服務帳號連到公司 LDAP（AD），以已驗證的公司帳號查詢群組。查詢與組織結構的轉換可封裝於內部 adapter，外部開發使用合成組織資料。

| 資料 | 調查所得的表示方式 | 合成範例 |
| --- | --- | --- |
| 使用者所屬組織 | 目錄以成員關係找出使用者所屬群組，既有查法取第一筆群組的 `cn`（群組名稱）作為單一 `OrgID` 字串。 | 某位成員的 `OrgID` 為 `Section-A`。 |
| 群組樹 | 每個父群組對應其直接子群組清單。由群組條目的成員資料辨識子群組，再取其 `cn` 作為節點名稱。 | `Function-A → Department-A → Section-A` 是兩層父子關係。 |
| 主群組與所屬群組配對 | 將每個群組展開成「自身及所有後代」的 `(maingroup, subgroup)` 配對，包含自己對自己的配對。筆記中的表以兩個文字欄位組成複合主鍵。 | 以 `Function-A` 為主群組時，配對包含 `(Function-A, Function-A)`、`(Function-A, Department-A)`、`(Function-A, Section-A)`。 |

### 內部既有系統如何使用群組

依調查，既有系統先查個人角色覆寫。有覆寫就採用該角色，否則以使用者的 `OrgID` 查配對表的 `subgroup`，找到設有角色的 `maingroup`。角色綁在主群組上，子群組成員因此可繼承 `user` 或 `admin`。兩個來源都沒有授權時，結果為 `nonuser`，預設拒絕。若後續採用這種模型，Process Flow 仍需自行定義各角色的操作範圍及逐 flow 權限。

筆記中的整合構想是讓應用取得「使用者對應 OrgID」及「由 OrgID 解析角色」兩項結果。LDAP 查詢留在內部 adapter，角色配置由應用管理。這兩項是日後可能需要的能力，現行 `VerifiedIdentity` 承載登入身分與公司帳號。

### 查詢、更新與待釐清事項

- **查詢與更新。** 筆記記載首次登入查詢並將 OrgID 存入資料庫，群組樹由背景工作定期重建。筆記的逾時參考值為單筆查詢 5–10 秒、全樹查詢 30 秒以上。若採用同步的 `python-ldap`，可交由執行緒池處理，避免阻塞非同步 API。組合查詢時，使用者輸入須依 LDAP filter 規則跳脫。
- **查無群組與查詢失敗。** 既有做法在依賴群組授權時採 fail-closed。目錄無法連線或查無群組時，群組解析結果為 `nonuser`，並記錄拒絕事件以供追查。這是授權階段的結果，使用者的登入身分仍由 TSSO 驗證。
- **啟用前再確認。** 「取第一筆」是既有查法，主歸屬的判定規則仍待確認。一人隸屬多個群組時，要顯示哪個組織或是否全部呈現？若將來按組織授權，同時繼承不同角色時如何決定？成員轉調或被移出群組後，已保存的 OrgID 和群組樹應在多久內更新？這些問題留到啟用相應功能時決定。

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

打開 [本機 Viewer](http://localhost:3000)，點 **Sign in** 前往假 SSO。可以用 `alice`、`bob` 或 `casey` 登入，這三個內建測試帳號的密碼都是 `process-flow-test`。另提供十個數字測試帳號 `1` 到 `10`，密碼與帳號相同（`1/1`、`2/2`、…、`10/10`）；啟動假 SSO 時會補入既有帳號資料庫。短帳號與短密碼僅供這些內建合成帳號使用，自行註冊仍維持原有長度要求。選 **Create a test account** 可註冊自己的測試帳號，註冊完成會直接登入並回到原頁。首頁顯示目前帳號，按 **Sign out** 可切換帳號。用 `curl -i http://localhost:8000/api/bootstrap` 可另外確認匿名請求收到 `401`。

假 SSO 簽發的 ID token 以 `preferred_username` 模擬 TSSO 的公司帳號。內建帳號 `Alice` 登入後會取得 `preferred_username = alice`、`sub = synthetic-alice` 和 `name = Alice (test account)`。自行註冊的帳號也使用同一規則，`preferred_username` 取自正規化為小寫的登入帳號。開發模式預載這三個合成身分供管理者搜尋，新註冊者登入後也會出現在名單中。

假 SSO 將帳號存到 `.data/mock-oidc-accounts.sqlite3`。使用 `run_local_sso.sh api` 時，應用資料預設存到獨立的 `.data/process-flow-auth-dev.sqlite3`。每個帳號登入時都有自己的 `userId`，只要保留帳號資料庫和相同的 issuer，重啟後 ID 也相同。帳號使用合成資料。後續的角色和 flow 權限由 Process Flow 根據 `userId` 管理。

可用無痕視窗確認 Viewer 顯示登入頁。要檢查 API，執行 `curl -i http://localhost:8000/api/auth/me`，未登入應收到 `401`。舊設定 `PROCESS_FLOW_AUTH_MODE=off` 會使 API 啟動失敗，更新後請移除該設定並重啟 API。

需要更換 port 時，在三個終端機設定相同的 `PROCESS_FLOW_SSO_DEV_API_PORT`、`PROCESS_FLOW_SSO_DEV_VIEWER_PORT` 或 `PROCESS_FLOW_SSO_DEV_MOCK_PORT`。啟動指令會同步產生 API URL、Viewer origin 和假 SSO 回呼。預設 issuer 為 `http://127.0.0.1:9000`，Viewer 和 API 均使用 `localhost`。

## 公司內部 adapter

TSSO 選用下表的 `session` 模式。內部部署將 adapter 放在 API Python 環境可 import 的 module，例如 `company_auth.tsso_provider`，由該檔案匯出 `create_provider()`。設定 `PROCESS_FLOW_AUTH_MODE=adapter`、`PROCESS_FLOW_AUTH_ADAPTER=company_auth.tsso_provider`、`PROCESS_FLOW_AUTH_API_ORIGIN` 和 `PROCESS_FLOW_AUTH_VIEWER_ORIGIN`。兩個 origin 使用 HTTPS。Viewer 的 API base URL 設為瀏覽器能連到的 API 位址，cookie session 的 Viewer 與 API 須同站，亦可部署在同一 origin。跨 origin 的瀏覽器 API 請求只允許指定的 Viewer origin。

| `PROCESS_FLOW_AUTH_FLOW` | adapter 方法 | 部署行為 |
| --- | --- | --- |
| `session`（預設） | `begin_login()`、`complete_login()` | `begin_login()` 回傳 IdP 登入 URL。`complete_login()` 驗證 IdP 回應與交接參數，回傳 `VerifiedIdentity`。FastAPI 建立八小時的 app session，Viewer 可登出。 |
| `request` | `authenticate_request()` | 驗證每次請求帶來的公司憑證或可信閘道身分，再回傳 `VerifiedIdentity`。瀏覽器的登入和登出由公司入口負責，部署需讓 Viewer API 請求自動攜帶可驗證的身分。 |

`VerifiedIdentity` 提供穩定的 `issuer`、`subject`，以及選填的 `display_name` 和 `preferred_username`。API 用 issuer 和 subject 的組合衍生應用的 `user_id`，`get_current_user(request)` 可供後續權限檢查使用。接入前要確認 issuer 和 subject 的穩定性，尤其是改名、換信箱、切換 IdP 或重新註冊應用時。request 模式的 adapter 須以公司指定方式驗證請求，若接收閘道標頭，部署須限制 API 後端只能經過信任的閘道，並由閘道清除外部傳入的身分標頭。若請求使用瀏覽器自動附送的憑證，內部入口也須處理沒有 `Origin` 的跨站請求。

session 模式的 callback 固定為 `<API origin>/api/auth/callback`，預設接收 `GET`，可用 `PROCESS_FLOW_AUTH_CALLBACK_METHOD=POST` 改為接收表單回呼。核心將單次登入交易綁定瀏覽器並提供預期的 `state`、`nonce` 與 PKCE 參數。adapter 驗證回應，將預期的驗證失敗回報為 `IdentityProviderError`。若 Viewer 日後啟用自動登入，授權碼交換或驗證失敗時應停在錯誤畫面，讓使用者手動重試，並限制自動轉址次數與時間以避免迴圈。

正式部署須用公司信任的 CA 驗證與 IdP 的 TLS 連線，並確保反向代理與 API 的 access log 省略 callback query string，以免記下授權碼。登入交易與 session 目前只存於單一 API process 的記憶體，重啟後要重新登入。沿用此儲存方式時，整個部署只執行一個 API worker。需要多 worker 或多副本時，須讓它們共用登入交易與 session。

業務 API（含 dashboard、fixtures、預覽和匯出）一律要求登入。就緒檢查 `/api/health` 可匿名呼叫。開發模式的 API 僅接受來自 loopback 且 Host 為 loopback 的請求。

Viewer 使用 `GET /api/auth/me` 取得 `userId`、`displayName`、`preferredUsername`、`isSuperManager` 和 `canSignOut`。匿名請求會收到 `401`。登入前可以存取 `GET /api/auth/login` 和 session 模式的回呼。`GET /api/auth/login` 接受選填的 `returnTo`，值必須是 Viewer 站內路徑。session 模式的 `POST /api/auth/logout` 要求登入，成功時回傳 `204` 並撤銷該 app session。

## 應用層先做的範圍

- **Flow owner。** 建立、另存或草稿發布時由後端記錄該次操作人的 `user_id`，Owner 顯示最近驗證的公司帳號。一般編輯保留歸屬。個人 flow 可由本人或 Super Manager 刪除，刪除時也核對 revision；舊 flow 及內建範例由現任 Super Managers 共管。
- **管理者。** 初次部署設定 `PROCESS_FLOW_INITIAL_SUPER_MANAGER_ID` 為第一位管理者的穩定 `userId`（可先登入從 `/api/auth/me` 取得）。名單為空時才會套用，未設定時正式環境不會自動授權。假 SSO 預設由 `alice` 擔任。管理頁的 Super managers 分頁可依帳號前綴搜尋並授權或撤銷；至少保留一位，撤銷於下一次 API 請求生效。正式環境目前可搜尋已登入且提供公司帳號的人員，正式未登入人員來源仍待內部確認。
- **升級與還原。** SQLite schema 19 升級前備份。從 18 升級保留現有歸屬，新增授權為空。全庫 ZIP 匯出、重設及還原限 Super Manager。新版 ZIP 內 flow 記錄使用 schemaVersion 5，同時保存歸屬與 accessGrants。舊版 4 保留歸屬，3 匯入為共管，兩者均以空授權名單起始。重設與 ZIP 不變更管理者名單。
- **Flow families。** SQLite schema 20 新增全域 family 清單。登入者可讀取，只有後端核對為現任 Super Manager 的帳號可以從 Management 新增選項。選取 family 沿用逐 flow 編輯權限或草稿歸屬。全庫 ZIP 保存完整清單，舊三檔 ZIP 以空清單還原。
- **逐 flow 權限。** Viewer 可檢視、預覽、觸發 CDB 匯出或另存。Editor 可編輯整個 flow。Owner 管理 Viewer 與 Editor，Super Manager 可管理所有正式 flow。首頁依 bootstrap 回傳的可見 flows 做搜尋、排序及分頁。`canEdit` 開放首頁 `⋯ → Configuration` 的 Family 設定。後端依已驗證的 `user_id` 檢查編輯權與 revision。Family 分類與授權各自儲存。`canManageMembers` 開放首頁 `Permissions` 分頁與 Management 的 `Permission Management` 入口，兩者共用成員介面與 API。介面按 Editor 與 Viewer 分組，從目標角色的 `+` 搜尋並授權，移動另一組成員時先確認，從成員列撤權。Super Manager 可從 Management 代為授權，支援結束後手動撤權。任何副本均屬於建立者，從空成員清單開始。
- **授權儲存。** SQLite 的 `flow_access_grants` 以 `(flow_id, subject_type, subject_id)` 為主鍵。現行 API 支援 user，資料表預留 group。開放群組前須確認穩定群組 ID、子部門是否繼承、變動生效時間及個人／群組角色的合併規則。
- **草稿與衍生資料。** 新草稿以 draft_owners 綁定已驗證的建立者。沒有可信歸屬的舊稿封存。工作看板共享排隊與執行總數，私人草稿工作的詳情僅提交者可見。共用欄位允許可編輯者提案，跨 flow 審查由 Super Manager 負責。
- **後端授權。** 從 `get_current_user(request)` 取得 `user_id`，依應用內當下的授權檢查列表、直接讀取和各項操作。也要涵蓋間接回傳資料的 bootstrap、預覽、匯出及共用欄位審查。Viewer 依相同規則呈現內容與操作。
- **外部驗收案例。** 準備兩個合成帳號和一個測試 flow。授權前，帳號可登入但看不到該 flow，直接呼叫其業務 API 也被拒絕。授權其中一人後，只有該帳號可執行獲准操作。撤權後，同一 session 的下一次請求即套用新權限。
- **唯讀畫布。** Viewer 開啟已授權的 flow 時，畫布仍需保存 React Flow 測得的節點尺寸，才能顯示節點與連線。驗收時從首頁開啟 flow，確認節點與連線可見，畫面標示 `View only` 且更新按鈕停用。縮放與平移只影響目前檢視，操作後應可直接返回首頁。
- **既有資料。** 升級前的舊草稿只有前端填寫的 `user`。若內部已有需保留的 flow 或草稿，啟用資料歸屬前須由資料負責人確認如何對應正式帳號，以及無法對應時由誰處理。 [現行草稿 API](../../apps/api/src/process_flow_api/main.py)

## 仍需內部調查

### 第一版優先調查：搜尋尚未登入的同事並預先授權

管理者要能在指定 flow 輸入公司帳號的第一個字元，從候選名單選取從未登入 Process Flow 的同事並授予檢視權。該同事首次通過 TSSO 登入時，就應看得到這個 flow。目前已確認的是依已知帳號查詢群組的能力；可供管理者搜尋的人員來源，以及目錄人員與本應用 TSSO 身分的對應方式，仍待內部確認。

| 詢問對象 | 請在內部確認的問題 |
| --- | --- |
| 人員目錄負責人 | 哪個核准的目錄、服務或同步名單涵蓋尚未登入本應用的同事？後端需申請哪些讀取權限？允許依公司帳號第一個字元做前綴搜尋嗎？最短輸入、回傳筆數與查詢頻率有何限制？若即時查詢受限，是否允許同步必要欄位供本機搜尋，更新頻率為何？ |
| 人員目錄與 TSSO 負責人共同確認 | 管理者選定一筆人員資料時，是否能取得此人對 **Process Flow 這個 client** 的 `iss`、`sub`？若要等首次登入才取得，搜尋結果能否提供一個穩定且不重用的識別值，讓後端在登入時由已驗證的身分取得同一值，或透過受信任的服務做一對一對應？請確認帳號改名、停用及離職後重建時，兩側識別值如何變化。 |
| 目錄權限與資料治理負責人 | 哪些管理者可搜尋哪些人？如何辨識可授權的在職帳號並排除已停用帳號？哪些欄位可用於搜尋、顯示、保存或快取，保存期限為何？名單何時反映改名或停用？若姓名可顯示，用什麼欄位協助管理者區分同名者？ |

**影響的設計決定。** 若可預先取得可信的 `iss`、`sub`，即可依現行規則推導 `user_id`。若只有可驗證的穩定目錄識別值，則可先依該值保存待生效的授權，首次登入並確認唯一對應後，再將授權綁到 `user_id`。若無法確認對應，維持預設拒絕。姓名與可能重用的公司帳號只供搜尋和辨識。

**內部驗證方式。** 請用一個從未登入此應用的測試帳號，先確認輸入第一個字元可找到該人，再以同一帳號首次登入，驗證搜尋結果可唯一對應到該次登入身分。整合後以一個測試 flow 驗收：先授權再首次登入應可檢視；若在首次登入前已撤權，或由另一個同名帳號登入，均應拒絕存取。對外只需回填支援能力、欄位語意、限制與驗證結果。

### 其他內部調查項目

| 優先時機 | 請在內部確認的問題 | 影響的決定 |
| --- | --- | --- |
| 設計帳號管理時 | 公司帳號改名、轉調或離職後重建時，`sub` 如何變化？重新註冊 client 或更換 issuer 時，既有使用者如何對應？`preferred_username` 是否可能重用？ | 如何延續同一人的 flow 權限，以及如何避免新帳號承接前人的授權。 |
| 決定正式 session 時限前 | 公司帳號停權後，既有應用 session 最晚多久必須失效？是否接受目前最長八小時的時窗？ | 決定是否可沿用現有 TTL，或需縮短時限、加入撤銷機制。應用內角色或 flow 撤權則由每次請求檢查。 |
| 第一次內部串接時 | 如何取得測試 client、測試帳號和登記 callback？實際回呼使用哪個 HTTP method？token endpoint 接受哪種 client 驗證方式？如何取得受信任的簽章公鑰及處理輪替？ | 內部用一次完整登入驗證回呼、換碼、`state`、`nonce`、PKCE S256 與 ID token 驗證，記錄可沿用的 adapter 設定。 |
| 上線前 | 正式 Viewer 與 API 能否同站部署？API 是否需要多 worker 或多副本？ | 決定 cookie 的部署位置，以及是否需要共享登入交易與 session 儲存。 |

內部接入完成後，用測試帳號驗證登入、應用登出、已授權操作及越權拒絕。後續匯入外部新版時沿用內部 adapter 與部署設定，重驗同一組行為。回填此文件時只記錄可分享的欄位語意、行為、政策時限與實測結論。內部文件、網址、憑證、token、實際帳號、群組名稱與目錄查詢細節留在公司內部。
