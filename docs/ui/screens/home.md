---
title: Home / Process Flow
status: normative
owner: integration.platform
audience:
  - developers
  - QA
last_verified: 2026-11-10
last_verified_commit: 6a7c9a7d
source_of_truth:
  - apps/viewer/app/page.tsx
  - apps/viewer/app/flow-list.tsx
  - apps/viewer/app/flow-row.tsx
---

# Home / Process Flow

路由為 `/`。首頁以單列清單顯示 bootstrap 回傳的可存取 flows。桌面每列顯示 Name、Family、Owner、Version 和 Revision。620px 以下的畫面在名稱下方顯示 Family，再列出 Owner 和版本資訊。未分類的 flow 顯示 `Unclassified`。

點名稱前往 `/flow-editor?flowId=<id>`。清單標題旁的 `Create Flow` 開啟空編輯器。搜尋可依名稱或畫面上的 Owner 做不分大小寫的部分比對。預設依名稱升冪排列，另可選名稱降冪或 Owner 升冪。搜尋與排序在前端執行，每頁 10 筆，變更查詢或排序後回到第一頁。頁面顯示總筆數、命中數與目前範圍，並有獨立的載入中、載入失敗、空清單和搜尋無結果狀態。

Owner、Super Manager 和 Editor 可從列右側的 `⋯ → Configuration` 開啟該 flow 的設定。視窗顯示 flow 名稱與 Owner，預設顯示 `Family`。可指定現有 Family 或選 `Unclassified`，按 `Save Family` 後，該列即時顯示更新的 Family 和 revision。搜尋、排序與頁碼會保留。若另一個工作階段已更新 flow，按 `Reload flow` 載入最新值再重新選擇。

`canManageMembers` 為 true 時，視窗也提供 `Permissions` 分頁，與 Management 共用成員介面。切換分頁會保留尚未儲存的 Family，關閉視窗會捨棄選擇。Esc 關閉選單或視窗後，焦點回到該列的 `⋯`。若重新載入後編輯權被撤銷，焦點回到 flow 名稱，整列移除時則回到清單標題。 [權限視窗操作](management.md)

頁首的 `Geometry` 選單包含幾何編輯器及配置在首頁的 generators。`Tools` 選單提供 Wafer arrangement。頁首也提供 Management 和帳號控制。Bootstrap 失敗時可按 `Retry`，此時仍可從選單開啟幾何編輯器與 Wafer arrangement。[Wafer arrangement](wafer-arrangement.md)

右側常駐全域 [Export Jobs](../components/export-jobs.md) 入口，初次載入收合。顯示目前browser的全部
進行中工作及最近20筆終態紀錄；切換至Flow Editor或其他頁面持續更新。點清單外部自動收回，原點擊操作仍生效。

驗收時以 24 筆合成 flows 檢查搜尋、三種排序及三頁結果。用鍵盤開啟 flow、選單與設定視窗，確認切換分頁及關閉後的焦點位置。以 320px、390px 檢查長名稱可換行，頁面無橫向捲動。直接進入首頁或跨頁切換時，畫面各有一份 Export Jobs 清單。
