---
title: Process Flow 資料模型
status: normative
owner: integration.platform
audience:
  - developers
  - QA
last_verified: 2026-11-12
last_verified_commit: 397cdb08
source_of_truth:
  - apps/api/src/process_flow_api/models.py
  - packages/kernel-py/src/process_flow_kernel/application/flow_compiler.py
  - apps/viewer/lib/process-flow/types.ts
---

# Process Flow 資料模型

本文件定義 persistence、API、compiler 與 viewer 共用的資料契約。ProcessFlow schema 為 3；FlowDraft schema 為 2；SQLite schema 為 20。這三個版本與使用者填寫的 `version`、防止覆寫的 `revision` 各自獨立。

## 1. 範圍

Flow 自有完整拓樸與 configuration；不再拆成 flow template 和 flow instance。已建立的 flow 更新原 ID，新 flow 在第一次保存前可使用 draft。此版沒有 flow lifecycle、template/product 分類、啟停狀態或歷史版本還原。ProcessStepTemplate 的既有管理功能保留。

## 2. 主要物件

| 物件 | 擁有內容 | 角色 |
| --- | --- | --- |
| ProcessStepTemplate | Ports、parameter definitions、program | 可重用的製程定義 |
| ProcessFlow | Definition、bindings、所有候選 recipes 與採用選擇 | 正式流程；拓樸合法，設定可未完成 |
| FlowDraft | Metadata、configuration、nodes、edges、viewport、目前編輯候選 | 可保存未完成拓樸與無效的暫存參數 |
| GeometryEntity | Catalog ID、metadata、GeometryStructure | 可由 catalog binding 引用 |
| GeometryDocument | 無 catalog ID 的 geometry 內容 | Generator／preview 的結果內容型別 |

## 3. Ownership

新 flow 的 owner 由後端從已驗證身分指定，包含草稿發布與另存。個人歸屬以 ownerUserId 判斷，owner 顯示公司帳號。既有資料升級後由 Super Managers 共管。逐筆刪除須通過當下的歸屬與 revision 檢查。

Flow 的 `definition` 與 `configuration` 屬於該 flow；修改既有 flow 只更新該 ID，不會傳播到其他 flow。StepRef 仍引用 ProcessStepTemplate；catalog binding 仍引用 GeometryEntity，並非複製 geometry catalog。

`origin` 是弱來源記錄，不是 runtime 依賴，也不提供來源內容。來源更新或刪除不影響副本。Step program 的既有更新行為不等於 flow 歷史版本管理。

## 4. 基本資料規則

- 所有正式 flows 的 `(name, version)` MUST 唯一。
- Flow ID 由建立 API 產生；fixture／migration 保留給定 ID。
- 建立 `revision = 1`；成功更新加 1。更新和刪除 MUST 比對呼叫端 revision，過期回 409。
- `version` 是使用者標籤，不解析為版本順序。
- JSON 不接受非有限數字、未知欄位、embedded binding 或舊 flow payload。
- `stepRefId`、`flowInputId`、`edgeId` 各自在同一 flow 內唯一；recipeId 只需在同一站內唯一。

## 5. ProcessStepTemplate


`ProcessStepTemplate` 定義一個可執行 process node 的 ports、parameters 與 module path。
在 PnP 範例中，它宣告 primary port `main_geometry`、auxiliary port `die_geometry`、唯一 output
`result_geometry`，以及 parameter `placements`。

| 欄位 | 型別 | 必填條件 | Request 省略時 | 契約 |
| --- | --- | --- | --- | --- |
| `schemaVersion` | integer literal | yes | `2` | MUST equal `2`。 |
| `status` | `enabled \| disabled` | no | create: `enabled`; update: preserve current | Controls new usage; disabled templates retain their references and data。 |
| `id` | identifier | yes | none | Immutable snapshot identity。 |
| `version` | non-empty string | yes | none | Opaque metadata label；內建 fixture 與 editor default 使用 `V0.0.0`，不得 parse、sort 或驅動行為。 |
| `name` | non-empty string | yes | none | Human-facing name。 |
| `category` | non-empty string | yes | none | Dot-delimited category MAY 表達 hierarchy。 |
| `program` | string | yes | none | Extensionless relative module path under `process_flow_steps`；每個 segment MUST match `[A-Za-z0-9_-]+`。 |
| `description` | string | no | `""` | Human-facing description。 |
| `owner` | non-empty string | yes | none | Owning team or domain。 |
| `inputPorts` | `GeometryInputPort[]` | yes | none | MUST 包含 exactly one primary port；陣列順序決定接口與上游分支由上到下的排列。 |
| `outputPorts` | `GeometryOutputPort[]` | yes | none | MUST 是 exactly one `result_geometry`。 |
| `parameterDefinitions` | `ParameterDefinition[]` | yes | none | 詳見 Parameter Schema。 |

### 5.1 Port 規則

| 欄位 | Input port | Output port |
| --- | --- | --- |
| Identity | `portId` | `portId` |
| Data type | literal `"geometry"` | literal `"geometry"` |
| Display | non-empty `name`、optional `description` | non-empty `name`、optional `description` |
| Requiredness | `required`, default `true` | not applicable |
| Role | `primary` or `auxiliary` | not applicable |

Port invariants：

- MUST 有且只能有一個 `role: "primary"` 的 input，且其 id MUST 是
  `main_geometry`、`required` MUST 是 `true`。
- 其他 input ports MUST 使用 `role: "auxiliary"`。
- `inputPorts`順序是display/layout metadata，可透過受限PUT重排；完整port definitions仍保持鎖定。
  Primary上游與step同排；宣告在primary之前的auxiliary分支在上方，之後的在下方。
  連線與execution仍依`portId`及`role`解析，不得依陣列位置推斷primary。
- MUST 有且只能有一個 output，id MUST 是 `result_geometry`。
- 本版所有 ports 的 `dataType` MUST 是 `geometry`。
- Process module 以 `ProcessStepContext.state` 操作 primary geometry，並以
  `require_geometry(portId)` 取得 auxiliary geometry。

### 5.2 Parameter 規則

Geometry MUST NOT 出現在 parameter value union。`controlType` 是 rendering contract，
`valueType` 與 validation 才是 data contract；但 static `optionSource` 另有 enum 語義，
提供時 values MUST 屬於 options。完整規則見
[Parameter Schema](./reference/parameter-schema.md)。

每個 `ParameterDefinition` MAY 提供 `defaultValue`。它使用與 persisted
`parameterValues` 相同的 shape 與 validation，且不得是 `null` 或空字串；省略表示沒有
step-level default。此值只用於初始化 authoring draft，不會由 compiler 隱式套用。


## 6. ProcessFlow

```typescript
type ProcessFlow = {
  schemaVersion: 3;
  id: string;
  name: string;
  version: string;
  owner: string;
  ownerKind: "user" | "super_managers";
  ownerUserId?: string;
  family?: string;
  canDelete?: boolean; // API response only
  canEdit?: boolean;
  canManageMembers?: boolean;
  description: string;
  revision: number;
  origin?: { flowId: string; revision: number };
  definition: {
    flowInputs: FlowInputDefinition[];
    stepRefs: StepRef[];
    flowEdges: FlowEdge[];
  };
  configuration: FlowConfiguration;
};
```

`family` 為一個全域清單中的名稱，省略表示未分類。草稿使用 `state.metadata.family`。更新時省略保留原選擇，傳入 null 或空白可清除。發布時省略則採用草稿的 family。

`StepRef` 保留 `stepRefId`、`stepLabel`（省略或空白時顯示 step name）、`processStepTemplateId`。不含 `parameterDefaults`。Definition 不保存畫布座標或目前查看的 recipe。

FlowInputDefinition 宣告 `flowInputId`、name、可選 `inputLabel`、description、dataType=geometry、required 與可選 geometryConstraints。Constraints 支援 entityTypes（完全匹配）、categories（完全或點分隔子分類）、structureFormats（完全匹配）；空或省略清單表示不限制。

`inputLabel` 是 flow-local 的節點標籤，與 `name` 分開儲存，適用 generator 與 catalog 來源，允許重複。非空字串去除首尾空白；省略、null 或空白表示未設定，API 回傳省略此欄位。編輯器新增 generator input 時，以 generator definition 的 `label` 原樣預填並保存，與新增 step 時使用 template name 的規則一致；舊資料不回填。未設定時 generator 節點顯示 generator 名稱，catalog 沿用 geometry name／input name fallback。切換來源保留已填 label；label 不改變 `flowInputId`、binding 或幾何結果。Flow、draft、Start from 分支及 fixture 匯出均保留此欄位，維持現有 schema 版本。

後續 pkg-to-flow 工具可由 `inputLabel` 找到 `flowInputId`，再存取 `configuration.inputBindings[flowInputId].parameters[field]`；process step 則使用 `stepLabel`。目前不強制唯一，也不實作 mapping 或重名消歧。

FlowEdge 為 `{edgeId, source, target}`；source 是 `{kind: 'flowInput', flowInputId}` 或 `{kind: 'stepOutput', stepRefId, outputPortId}`；target 為 `{stepRefId, inputPortId}`。

正式拓樸至少有一個 input 和一個 step，必須無環、所有引用有效、每個 required port 有唯一來源，且恰好一個 terminal。Optional flow input 仍可連到 required port；是否需要實際 binding 依執行依賴而定。單一 terminal 規則見 [ADR-0002](architecture/decisions/0002-single-terminal-flow.md)。

## 7. FlowConfiguration 與 RecipeCandidate

```typescript
type FlowConfiguration = {
  inputBindings: Record<string, GeometryBinding>;
  stepConfigurations: Record<string, {
    recipeCandidates: {
      recipeId: string;
      name: string;
      description: string;
      parameterValues: Record<string, ParameterValue>;
    }[];
    selectedRecipeId: string | null;
  }>;
};
type GeometryBinding =
  | { kind: 'catalog'; geometryId: string }
  | { kind: 'generator'; generatorId: string; generatorVersion: number;
      parameters: Record<string, unknown> };
```

Map keys MUST 對應 definition 的 input／step。允許未設定 binding、未建立 step configuration、空候選集合及 `selectedRecipeId: null`。非 null 的 selectedRecipeId MUST 指向同站候選，禁止回退第一組。刪除採用候選後設為 null。

正式儲存驗證每一組候選已提供值的名稱、型別、範圍、enum 與其他 validation，包括非採用候選；可以缺少 required 參數。`required` 的完整度在執行／compile 的實際依賴 closure 才檢查。

正式 `parameterValues` MUST 只以省略 key 表達缺值；UI 清空參數時移除 key，不以 `null` 或 `""` 表達。`0`、`false`、`[]` 及合法的 `{ "items": [] }` 是已提供值，MUST 保留；`fieldGroupArray.minItems` 的完整度仍在執行時檢查。巢狀 repeat item 的 `values` 依同樣規則處理；即使其最後為 `{}`，也不得移除 item、改變集合順序或刪除 `items`、`itemId`、`index`、`values` 結構欄位。

缺值正規化 MUST 依站點的 `ProcessStepTemplate.parameterDefinitions`（巢狀時使用 `itemParameterDefinitions`）進行：只將已宣告 parameter property 的舊 `null`／`""` 轉為省略 key。不得對整份 JSON 任意遞迴刪空值、移除集合元素或正規化其他 JSON，例如 generator parameters。未知 key 與其他無效的非空值 MUST 保留並回報原驗證錯誤，不能藉清除資料通過驗證。此相容處理不放寬 `defaultValue` 規則。

正式儲存、載入、匯入與執行入口 MUST 使用相同缺值語義。讀取舊正式 flow 時回傳正規化的相容表示，不修改原資料或 revision；下次正式儲存／commit／匯入時寫入 canonical values，無須資料庫 schema migration。Compiler 將缺少的選填值轉為 Python `None`，不得反向將 runtime `None` 持久化為參數 key 的 `null`。完整規則見 [Parameter Schema](reference/parameter-schema.md)。

新增站點建立並採用 `Recipe 1`，完整複製該 step 目前明確宣告的 defaults。新增候選也複製 defaults，但不改變採用；複製候選則深拷貝目前查看的全部值並產生新 recipe ID。後續讀取、儲存與 compile MUST NOT 再補 defaults。

Generator binding 保存原 parameters，儲存不生成 geometry、不重新正規化或套入 defaults。Generator identity/version 必須存在；必要設定於預覽或執行時檢查。

## 8. FlowDraft

FlowDraft 使用 schemaVersion 2：`id, user, name, revision, createdAt, updatedAt, state`，可選 `origin`。Draft 僅用於尚未正式建立的 flow；建立、更新和 commit 都不接受 `target`。Revision 自 1 遞增；更新和刪除使用 CAS。列表跨 flows，無 template scope。

`state` 包含 `metadata`（name/version/owner/description）、完整 configuration、nodes、edges、viewport 及 `editingRecipeIds`。Node 保存 position，flowInput node 保存 definition，processStep node 保存 stepRef。Edge 保存畫布 source/target/handles。Viewport 為 x/y/zoom。

編輯既有 flow 時僅可直接更新正式 flow。`editingRecipeIds` 只決定面板查看內容，不改變採用。新 flow 的草稿格式合法即可保存，不要求拓樸或參數完整。

Draft 的 recipe `parameterValues` 是 raw 編輯狀態，MAY 保留錯誤型別、超出範圍、未知 option、不完整 repeat 結構及舊 `null`／`""`，供重新載入時還原。Draft save／load 不套用正式資料的缺值正規化或參數語義驗證，但仍須符合外層 configuration、ID／採用選擇一致性及合法 JSON 格式。正式儲存／commit 才按 definition 正規化所有候選並驗證已提供值；失敗不清除草稿。UI 清空參數仍以移除 key 更新編輯狀態。

## 9. 更新與來源資訊

更新保留原 id、origin，拓樸與 configuration 可修改。編輯器 Start from 可將既有 flow 的 definition 與 configuration 深複製為尚未儲存的新分支；第一次正式保存才建立新 id、revision 1，來源內容與 revision 不變。新分支的 `origin` 記錄直接來源的 flowId 與載入時 revision，草稿保存與恢復時保留此來源；不是繼承來源自身的 origin。Flow 內部識別碼保留，ProcessStepTemplate 與 geometry catalog 引用仍共用。Origin 不設外鍵，也不追溯祖先鏈；此操作不加入歷史還原或分支合併。

## 10. 版本與移除欄位

Runtime MUST NOT 接受 ProcessFlowTemplate／ProcessFlowInstance、flow status、StepRef.parameterDefaults、embedded binding 或 embeddedGeometries。舊格式只允許在 SQLite migration 邊界讀取。GeometryDocument 是內容型別，不是新的 flow-local geometry store。

## 11. 驗證時機

| 操作 | 拓樸 | Recipe | Geometry |
| --- | --- | --- | --- |
| Draft save / load | 格式驗證，允許未完成 | 外層格式、ID／選擇一致性；保留 raw 無效值 | 兩種 binding 格式 |
| Flow save / draft commit / import | 完整合法拓樸 | 依 definition 正規化缺值；全部候選已提供值合法；可缺 required | 引用存在；不生成、不執行 |
| Full execute | 完整合法拓樸 | 實際依賴站點的採用候選完整 | 實際依賴 inputs 完整 |
| Step preview | 完整合法拓樸 | 目標與上游依賴完整 | 該 closure 所需 inputs |
| Input preview | 指定 input 可解析 | 無關站點不要求完整 | 只解析該 input |

停用 step 禁止新增引用。既有 flow 仍可讀取、執行及更新；更新僅保留的同 stepRefId/stepTemplateId 配對可繼續使用停用 step。

## 12. 草稿 commit transaction

`POST /api/process-flow-drafts/{id}/commit` 接受草稿 revision 與完整正式 flow create payload。先執行 authoring validation；在同一 transaction 重新檢查 draft revision、建立 flow、刪除草稿。任何失敗都保留草稿與原正式資料。既有 flow 透過 PUT 與 CAS revision 更新。

## 13. Compile、preview 與 export

先依 selectedRecipeId 取得有效參數，再分析 dependencies、檢查完整度並 compile。PnP 的 `placements: []` 只依採用 recipe 裁剪 auxiliary 依賴。非採用候選不參與運算。Kernel 只接收已解析 ExecutionPlan，不讀 repository 或候選集合。

Preview request 只接受完整 inline `flow: {definition, configuration}` 或 `flowId`，兩者擇一。快取 identity 包含 definition、configuration、step definitions、catalog geometry 與 target；切換採用、改值、改線或 binding 不能命中舊結果。JSON／CDB 匯出使用相同解析脈絡。

API 詳見 [Process Flow API](reference/process-flow-api.md)，SQLite 升級詳見 [Persistence](reference/persistence.md)。

## 14. 可完整執行的 PnP golden example

下列兩份文件搭配內建 geometry catalog 可直接執行。`scripts/check_golden_example.py` 逐層驗證 Pydantic、拓樸、compiler 與 kernel，結果恰有兩個 placed children。

### 14.1 ProcessStepTemplate

```json
{
  "schemaVersion": 2,
  "id": "step_tpl_pnp_golden",
  "version": "V0.0.0",
  "name": "PnP",
  "category": "assembly.pnp",
  "program": "pnp/pnp",
  "description": "Adapts and places auxiliary die copies on rectangle or polygon target regions.",
  "owner": "integration.platform",
  "inputPorts": [
    {
      "portId": "main_geometry",
      "name": "Main geometry",
      "dataType": "geometry",
      "role": "primary",
      "required": true
    },
    {
      "portId": "die_geometry",
      "name": "Die geometry",
      "dataType": "geometry",
      "role": "auxiliary",
      "required": true
    }
  ],
  "outputPorts": [
    {
      "portId": "result_geometry",
      "name": "Result geometry",
      "dataType": "geometry"
    }
  ],
  "parameterDefinitions": [
    {
      "id": "placements",
      "name": "Placements",
      "description": "Absolute target region with fixed hidden transform for each placed die copy.",
      "valueType": "placements",
      "controlType": "placementList",
      "required": true,
      "unit": "um"
    }
  ]
}
```

### 14.2 ProcessFlow

```json
{
  "id": "flow_pnp_golden",
  "name": "PnP Golden Flow",
  "version": "V0.0.0",
  "owner": "Super Managers",
  "ownerKind": "super_managers",
  "description": "Golden PnP process configuration.",
  "schemaVersion": 3,
  "revision": 1,
  "definition": {
    "flowInputs": [
      {
        "flowInputId": "incoming_panel",
        "name": "Incoming panel",
        "dataType": "geometry",
        "required": true,
        "geometryConstraints": {
          "entityTypes": [
            "panel"
          ],
          "categories": [
            "carrier.panel"
          ],
          "structureFormats": [
            "standard"
          ]
        }
      },
      {
        "flowInputId": "incoming_die",
        "name": "Incoming die",
        "dataType": "geometry",
        "required": true,
        "geometryConstraints": {
          "entityTypes": [
            "die"
          ],
          "categories": [
            "die.hbm"
          ],
          "structureFormats": [
            "standard"
          ]
        }
      }
    ],
    "stepRefs": [
      {
        "stepRefId": "pnp",
        "stepLabel": "Place HBM",
        "processStepTemplateId": "step_tpl_pnp_golden"
      }
    ],
    "flowEdges": [
      {
        "edgeId": "edge_panel_to_pnp_main",
        "source": {
          "kind": "flowInput",
          "flowInputId": "incoming_panel"
        },
        "target": {
          "stepRefId": "pnp",
          "inputPortId": "main_geometry"
        }
      },
      {
        "edgeId": "edge_die_to_pnp_aux",
        "source": {
          "kind": "flowInput",
          "flowInputId": "incoming_die"
        },
        "target": {
          "stepRefId": "pnp",
          "inputPortId": "die_geometry"
        }
      }
    ]
  },
  "configuration": {
    "inputBindings": {
      "incoming_panel": {
        "kind": "catalog",
        "geometryId": "panel_plp_310x310mm_glass"
      },
      "incoming_die": {
        "kind": "catalog",
        "geometryId": "hbm3_8hi"
      }
    },
    "stepConfigurations": {
      "pnp": {
        "recipeCandidates": [
          {
            "recipeId": "recipe_1",
            "name": "Recipe 1",
            "description": "",
            "parameterValues": {
              "placements": [
                {
                  "targetRegion": {
                    "type": "rectangle",
                    "bottomLeftX": -760,
                    "bottomLeftY": -520,
                    "topRightX": 640,
                    "topRightY": 480
                  },
                  "pose": {
                    "x": 0,
                    "y": 0,
                    "rotationZ": 0
                  },
                  "anchor": "center"
                },
                {
                  "targetRegion": {
                    "type": "rectangle",
                    "bottomLeftX": 760,
                    "bottomLeftY": -520,
                    "topRightX": 2160,
                    "topRightY": 480
                  },
                  "pose": {
                    "x": 0,
                    "y": 0,
                    "rotationZ": 0
                  },
                  "anchor": "center"
                }
              ]
            }
          }
        ],
        "selectedRecipeId": "recipe_1"
      }
    }
  }
}
```

## 15. Conformance

實作證據及仍存在的限制記錄於 [Conformance](conformance.md)。舊 UI evidence 是歷史資料，不是新資料契約或驗收結果。


## 共用資料欄位（Schema 17）

ProcessStepTemplate 的 `dataFieldDefinitions` 與 `dataFieldsRevision` 保存共用收集欄位；
RecipeCandidate 的 `dataValues` 以 field ID 保存各 recipe 的值。舊物件缺少這些屬性時，
定義／值視為空集合、欄位集合 revision 視為 1。既有 JSON schemaVersion 維持不變。

欄位包含 `id, name, valueType, reason, unit, min, max, status`，以及
`createdBy/At, updatedBy/At, approvedBy/At`。型別為 string、integer、float、boolean；
min/max 僅適用數字。名稱在同 template 內 strip + casefold 後唯一；ID 不因改名變動。

- 狀態只有 proposed / formal。所有欄位選填、無 defaults；未填時不產生 key。
- Proposed 保存原始 scalar 值，即使不符合型別或 range；不接受物件、陣列、null 或非有限數字。
  清空字串移除 key；0 與 false 必須保留。
- Formal 在所有寫入入口（包含草稿）嚴格驗證型別與 range。
- 審核涵蓋所有引用該 template 的 flows、草稿與所有候選 recipe。核准只修改狀態，
  不做隱含型別／單位轉換；所有已填值皆須通過。
- Proposed 可在審核介面改規格或移除；formal 不可由這些入口修改規格、移除或降級。
- 移除 proposed 欄位與所有相關 recipe 的該 key 必須同交易完成；只增加實際改寫
  flow／draft 的 revision。無封存、歷史快照或一鍵還原。
- Geometry compiler／kernel 仍只讀 parameterDefinitions／parameterValues，完全不使用 dataValues。

Flow／draft 建立、更新與草稿提交可帶選填的 `recipeDataEdits`（草稿提交放在 `flow` 中）。
每筆包含 `stepRefId`、`recipeId`、`dataFieldsRevision`。版本符合時，資料庫在同一交易更新列出的
recipes，採用請求中的 `dataValues`，空物件會清除採集值。規格版本不符回 409（`DATA_FIELDS_CHANGED`）。
未列出的既有 recipe 以 (stepRefId, templateId, recipeId) 識別並保留資料庫中的值，專用資料更新入口仍可使用。
未知或已移除的 field ID 回 409。新 recipe 與複製的值會驗證規格。審核 token 涵蓋規格、集合版本、
所有已填值及其來源 revision。核准／移除交易中重新檢查 token，過期回 409。
