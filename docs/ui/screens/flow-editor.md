---
title: Flow Editor
status: normative
owner: integration.platform
audience:
  - developers
  - QA
last_verified: 2026-11-06
last_verified_commit: aff005fa
source_of_truth:
  - apps/viewer/components/process-flow-editor/process-flow-editor.tsx
  - apps/viewer/components/process-flow-editor/step-editor-dialog.tsx
  - apps/viewer/components/process-flow-editor/geometry-input-editor-dialog.tsx
  - apps/viewer/components/geometry-generator/geometry-generator-editor.tsx
  - apps/viewer/components/process-flow-parameters/recipe-parameter-summary.tsx
  - apps/viewer/components/process-flow-save/save-information-dialog.tsx
  - apps/viewer/lib/process-flow/recipes.ts
---

# Flow Editor

Route: `/flow-editor`。`?flowId=<id>` 開啟編輯，`?draftId=<id>` 恢復草稿。舊 `&copy=1` 連結開啟原 flow、移除參數並提示目前在編輯原 flow。沿用原 topology editor 的三欄、圖形、參數、geometry、preview 與 export 元件。

## Sources 與保存

Start from… 顯示於 Create Flow 與恢復草稿的編輯器，提供 Flows／Drafts。選擇 Use as starting point 會載入完整 topology、geometry bindings、所有 recipe candidates 與採用狀態，建立尚未儲存的新 flow 分支。從草稿切換時會清除網址中的 `draftId`，原草稿仍保留。分支顯示 Unsaved changes 並允許 Save Draft，origin 記錄直接來源的 ID 與載入時 revision。名稱預填「來源名稱 (branch)」，相同 version 若重複則依序使用「來源名稱 (branch 2)」、「來源名稱 (branch 3)」。第一次正式儲存建立新 ID、revision 1，後續使用 Update flow… 更新分支。名稱／版本衝突時保留內容並提示修改。

Drafts 分頁維持 Resume；切換來源前須確認放棄未儲存內容。切換時只解除原草稿連結，不刪除該草稿；新分支可另存草稿、恢復後正式建立。直接使用 flowId 開啟或衝突後 Reload 仍編輯該 flow。新增 flow 預設從空畫布開始。正式 flow 不保存畫布座標；draft 保存 nodes、edges、viewport 和完整 configuration。舊 draft 的 `editingRecipeIds` 仍可讀取，但不控制 recipe 列表。

未正式建立的 flow 可 Save Draft；草稿儲存後狀態列顯示 Draft saved · Flow not yet created。第一次使用 Save flow… 建立正式 flow 並刪除草稿。正式儲存後網址改為 `flowId`，頁首切換成 Update flow…，新建專用的 Start from… 和 Save Draft 隨即隱藏。直接開啟既有 flow 同樣使用 Update flow… 更新原 ID，視窗標題與確認按鈕都顯示 Update flow。Save Draft 反覆使用同一草稿 ID，網址保存 `draftId`。Family 選單在正式保存與草稿詳情視窗開啟時載入最新選項，可選 Unclassified 清除。Start from 複製來源的 family。Name／Version／Description 在保存視窗編輯，Owner 由系統提供。拓樸不完整或已提供值無效時禁止正式保存；此時只有新 flow 可存草稿。Geometry／required recipe 尚未完成只阻擋相應預覽和執行。

409 保留全部編輯內容，既有 flow 可取消或確認 Reload 重新載入正式版本。草稿 commit 失敗不刪草稿；舊的既有-flow 草稿在資料庫遷移時刪除，其舊連結顯示 Draft unavailable，不進入空白編輯器。

## Library 新增位置

Geometry library 與 step library 支援點擊、Enter／Space 新增，拖曳則放在滑鼠落點。
點擊新增及 generator 建立新 geometry 時，以中央畫布當下可視範圍的中心計算位置，
換算目前平移與縮放後讓元件本體置中，不移動畫布、不自動 fit view。新增後沿用選取新元件的行為。
Generator 修改既有 input 時維持其位置。停用項目不可新增；拖曳結束不額外觸發點擊新增。

中心被節點占用時，在中心為基準的 7×7 候選格點中依距離由近到遠尋找可視範圍內的空位，
格點間距為新元件寬／高加 24 個畫布單位。使用既有節點實測尺寸，尚未量測時 geometry
使用 132×132、step 使用 248×132。每次新增最多檢查 49 個位置；沒有空位或畫布小於元件時
回退中心並允許重疊，不重新排版既有節點。Draft 持續保存新增後的座標與目前 viewport。

## Geometry 來源與重新編輯

畫布維持單擊接線、雙擊編輯。雙擊 geometry input 開啟單一 Geometry 編輯視窗：
generator binding 直接查詢保存 ID／version 的 definition 並帶入完整參數，不依賴
resolved preview geometry；catalog binding 顯示唯讀資料與 Preview；未設定則直接選擇來源。
不經摘要卡片、鉛筆或來源選擇器才能續編，不升級 generator 版本。

Header 顯示 input label、來源及 `Change source`。主要區域提供獨立的 `Label` 欄位，Name 仍留在 Advanced settings，修改其中一項不改變另一項。新增 generator input 時，Label 預填 generator definition 的完整名稱（例如 `DMY die generator`）；允許重複。既有未填 label 的 generator input 在載入保存版本的 definition 後，也將完整名稱直接填入欄位的 value，按 Apply changes 才保存；取消不改動 flow。使用者尚未編輯此預填值時，切換 generator 會跟隨新來源的名稱；既有或自行填寫的 label 則保留。清空後以 placeholder 提示來源的預設名稱，套用時移除 `inputLabel`，下次開啟再預填。未填 label 的 generator 節點與標題使用 generator 名稱；catalog 沿用原名稱 fallback。自訂 label 優先顯示於畫布、編輯視窗與 flow-input preview，畫布副標題保留去重後的來源／geometry／input 名稱。

Generator 編輯主體直接共用 Geometry
Generator page 的 `GeometryGeneratorEditorContent`：所有尺寸皆為工程預覽在上、驗證訊息與
參數在下，預覽 views 在 1024px 起雙欄、窄視窗單欄。Body 負責捲動，footer 固定提供
`Cancel`／`Apply changes`。
`Advanced settings` 預設收合，提供 Name、Required、Description、entity/category constraints、
唯讀連線數及 Flow input ID；修改 constraints 保留隱藏的 structureFormats。Delete geometry input
位於進階區域，沿用刪除節點、binding 與連線的獨立操作並關閉視窗。Generator 的進階區域
接在共用參數表單下方；catalog 繼續顯示唯讀資料與 Preview。

`Change source` 在同一個 dialog 切換內容；`Back to geometry` 取消選來源、保留原編輯草稿，
並忽略取消前尚未完成的來源請求。來源頁保留 catalog 搜尋與分類，每個 generator ID 只提供
一個 manifest label 入口；目前可續編來源與符合 constraints 的 generators 合併去重，
維持 registry 順序及 flowInputPicker 限制。選回目前 generator 保留編輯草稿；重新選回原
binding generator 使用保存版本與參數；其他 generator 使用所選 definition 的 defaults。

參數、來源、label 與 input 設定皆為 session 暫存。只有 `Apply changes` 一次寫回 definition 與
binding；generator 使用目前有效 preview 的 normalized parameters，僅修改 input 設定時保留
原 binding。無修改、來源未選定、generator 載入中或最新 preview 尚未有效時停用 Apply。
切換來源保留已填 label；未填時使用新來源的預設名稱。Label 去除首尾空白，既有 Name 不變。
Catalog Preview 使用暫存來源與 input 設定及 label，不先套用到 flow。站點／畫布的其他 preview
仍使用已套用的 flow 設定。正式保存使用 Flow Save，不新增 Geometry DB 紀錄。

Cancel、Close、Escape 與背景點擊放棄整個 session；單純開啟、預覽與取消不產生 dirty state。
修改既有 input 保留節點位置、連線與其他 bindings。版本載入失敗留在視窗顯示錯誤、Retry
及 Change source，不回退新版。預覽失敗可 Retry preview；版本／預覽請求在關閉、卸載、
取消選來源或切換來源後忽略過期回應，載入來源時禁止重複選擇。

Dialog 提供 focus trap；切換來源頁時焦點移至該頁標題，返回編輯時移至 input 標題。
Preview 的 Escape 只關閉最上層 preview；關閉編輯器還原先前焦點。
Geometry library 建立新 input 仍使用既有 generator `Define` 流程。

## 站點 recipes

### 共用 Data fields

Candidate recipes 右上角的玫瑰紅 Add data field 按鈕會開啟單一欄位的設定視窗。名稱、型別和提出原因必填，range／單位／操作人名稱選填；未提供姓名記為 unknown，相似名稱會提示沿用既有欄位。每次儲存立即將一個共用的 proposed 欄位寫入 DB，關閉視窗並回到新增按鈕。再次開啟會重置欄位設定。儲存失敗會保留輸入，版本衝突會重新載入欄位清單後讓使用者重試。

同一個 step template 的 recipes 共用採集欄位定義。Recipe 編輯頁以同一份欄位清單依序顯示計算參數與採集欄位。待核准欄位的名稱旁顯示 In proposed，核准後移除標籤並維持原順序。開啟 recipe 或視窗重新取得焦點時自動更新規格。載入失敗時可重試，已輸入的值會保留。

採集欄位均為選填，清空移除 key，0／false 保留。Proposed 的型別或範圍問題顯示在欄位旁，仍可保留原值。正式欄位不合法時需修正才能套用修改。欄位被移除時，需明確放棄該值後才能套用。

Apply changes 將採集值一起保留在 flow 的編輯狀態。依目前模式使用 Save flow…、Save Draft 或 Update flow…，儲存成功後採集值才會出現在審核頁。如果欄位規格在這次儲存前又變更，回到提示中的 recipe，確認最新規格並套用修改後再存。編輯狀態會保留。

Active recipe 摘要顯示所有待核准欄位與已填值的正式欄位。待核准欄位的名稱旁顯示 `Proposed`，未填值時顯示 `Not set`。這些欄位不參與 geometry 預覽／執行。管理介面連結可使用 `stepRefId`／`recipeId` 配合 `flowId` 或 `draftId` 直接開啟 recipe，開啟本身不產生未儲存修改。

### 候選 recipe 操作

站點總覽依序顯示 Step details、Active recipe 的套用選單和摘要，以及底部的 Edit recipe。按 Edit recipe 顯示 Candidate recipes，卡片列出名稱、ID、parameter 名稱並標示目前套用的 recipe。點卡片開啟同一視窗內的編輯頁。清單與表單從右側滑入，返回時反向滑動，站點標題與關閉按鈕固定。系統偏好減少動態效果時直接切換。

Apply changes 將名稱、計算參數與採集值寫回目前 flow 的編輯狀態，並返回清單。站點總覽和候選清單會提示 Unsaved recipe changes，Flow Editor 狀態列則提醒使用者儲存 flow。改回原值、成功儲存或載入其他內容後，提醒會隨之更新。Cancel、Back to candidates 或在表單按 Esc 捨棄本次表單的修改並返回清單。在清單按 Esc 返回總覽，在總覽按 Esc 或按右上角 Close 關閉站點視窗。保留既有 recipe description 資料。

- 新增站點建立並採用 Recipe 1，複製目前 step defaults。
- 列表右下 Add recipe 以 step defaults 預填編輯頁；套用修改時新增，取消不新增。非空列表新增時不改變採用；空列表新增後採用新 recipe。
- Apply recipe 選單直接改變 `selectedRecipeId`，不提供未套用選項。既有資料若有候選但未套用，保持原狀並提示手動選擇。
- 每張卡片右側 Delete 需確認；刪除已套用候選時採用下一個候選，沒有下一個才採用前一個。刪除最後一個後設為 null；空候選集合可保存。
- 已套用 recipe 的 placements 參數只顯示 placement graph，不列出每筆 placement；編輯頁仍可編輯每筆資料。
- 已套用 recipe 的所有 `fieldGroupArray` 依 definition 顯示唯讀表格，不限 RDL：每個 item 一列，首欄以 `itemNameTemplate` 與既有 index 命名，其餘欄位依 child definitions 的順序、名稱與單位顯示。保留資料列序與數值，不顯示 `itemId` 或原始 JSON。
- 摘要中的 scalar 顯示文字（保留 `0`／`False`），array 顯示清單；nested `fieldGroupArray` 遞迴顯示表格，placements 沿用唯讀 graph。未設定顯示 `Not set`、空群組／array 顯示 `No items`、不合法結構顯示 `Invalid value`，不補 defaults。placements 的空值與無效值沿用既有 preview 提示。
- 群組表格提供 caption、列／欄標題與可鍵盤操作的局部水平捲動區域；固定欄位寬度下長文字可換行，nested table 也在自身範圍捲動，不撐寬站點視窗。
- 刪除站點連帶移除 step configuration；刪除 input 移除 binding。
- 站點 Preview 依已套用於 flow 的採用候選與其上游依賴；recipe 編輯頁中尚未儲存的變更不影響摘要或站點 Preview。Geometry 編輯器的 catalog Preview 則依該視窗暫存來源。

## 驗收

| ID | 操作與預期 |
| --- | --- |
| UI-FLOW-001 | 建立合法拓樸；未完成 geometry／recipe 可正式存，未完成接線只能存 draft |
| UI-FLOW-002 | 由 Edit recipe 進入清單並建立兩組候選；在同一視窗開啟編輯、取消／儲存後返回清單，再回總覽由選單採用；刪除已採用者改採相鄰候選，刪除最後一個後為 null |
| UI-FLOW-003 | 保存／重載保留全部候選、選擇與 bindings，讀取不補 defaults |
| UI-FLOW-004 | 既有 flow 使用 Update flow…，更新保留原 ID 並遞增 revision。Start from… 和 Save Draft 僅顯示於新建與草稿編輯器 |
| UI-FLOW-005 | 新 flow 保存／恢復 draft 保留同一 ID、positions、viewport、候選與採用狀態；正式 Save 刪除草稿，舊 `editingRecipeIds` 可讀取 |
| UI-FLOW-006 | 模擬其他 client 更新；409 不丟內容，可取消或確認 reload；舊 `copy=1` 顯示編輯原 flow 提示 |
| UI-FLOW-007 | Input／上游 preview、JSON／CDB 匯出使用採用設定 |
| UI-FLOW-008 | Dialog focus、Escape、Tab、candidate labels 與鍵盤刪 node 正確 |
| UI-FLOW-009 | 已套用 placements 只顯示 graph；recipe 編輯視窗保留 placement 清單，空值／無效值顯示正確且 mobile 無水平溢出 |
| UI-FLOW-010 | RDL 與任意 `fieldGroupArray` 以 schema 驅動的表格摘要顯示，保留列序、編號、單位、0／False；nested group、array、placements 正確，缺值／空值／不合法結構不回退 JSON；切換採用 recipe 後摘要同步更新，窄視窗只在表格內水平捲動 |
| UI-FLOW-011 | Start from… 複製完整內容並預填不重複分支名稱，未修改也能用 Save flow… 建立新 ID／revision 1；後續以 Update flow… 更新分支，origin 記錄直接來源且來源不變；Save Draft／Resume／commit 保留 origin，取消切換與載入／儲存失敗保留內容，原草稿不被刪除 |
| UI-FLOW-012 | 在長 flow 尾端平移／縮放後，點擊或鍵盤新增 geometry、step 及 generator 新 geometry 出現在中央畫布中心附近，保持 viewport；連續新增避讓，無可用候選時回退中心；拖曳依落點且只新增一個，停用項目不可新增；bindings、預設 recipe、選取狀態與 draft 恢復正確 |
| UI-FLOW-013 | 同一 generator 只顯示一個名稱入口；續編保留保存版本與參數（含 0／False）；其他來源使用 defaults，catalog 搜尋／分類正常；取消選來源保留編輯草稿，取消後延遲回應不得替換草稿 |
| UI-FLOW-014 | 雙擊 generator input 直接顯示參數與工程預覽，即使 resolved geometry 失敗也可續編；catalog 顯示唯讀資訊與 Preview，未設定直接選來源；單擊接線維持 |
| UI-FLOW-015 | 參數、來源及 Advanced settings 僅 Apply 才一併寫回；Cancel／Close／Escape／背景點擊保留原 flow，無修改不能 Apply；套用只更新目標 input，位置、連線、其他設定與隱藏 constraints 保留；不寫 Geometry DB |
| UI-FLOW-016 | 保存版本失敗可 Retry 或 Change source，失敗保留 binding；無效／失敗／尚未完成的 preview 禁止套用且可重試；重複操作不重複請求，關閉／卸載後的回應無效；catalog Preview 使用暫存 binding，關閉 Preview 不套用 |
| UI-FLOW-017 | 1440×900、1024×768、390×844 的 generator 編輯主體與 Generator page 共用同一版面：預覽在上、參數在下、Advanced settings 最後；預覽 views 在桌面雙欄、窄視窗單欄，無 dialog 或 document 水平溢出；footer 固定，Tab focus trap／來源頁焦點切換／Escape／focus restore 正確，Preview Escape 只關閉最上層 |

舊 flow-template-editor 和 flow-instance-editor route 已移除。既有 screenshots 是歷史參考；新驗收應使用以上路由與契約。

Geometry 共用 Generator page 編輯主體的操作與三尺寸畫面見
[驗證紀錄](../evidence/shared-geometry-generator/README.md)。先前開啟即編輯的操作見
[歷史驗證紀錄](../evidence/geometry-input-editor/README.md)。
