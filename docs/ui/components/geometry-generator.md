---
title: Geometry Generator Framework
status: normative
owner: Process Flow UI
last_verified: 2026-11-06
last_verified_commit: aff005fa
audience:
  - frontend
  - API
  - QA
  - generator developers
source_of_truth:
  - packages/geometry_generators/src/process_flow_geometry_generators
  - apps/viewer/components/geometry-generator/backend-geometry-generator-dialog.tsx
  - apps/viewer/components/geometry-generator/geometry-generator-editor.tsx
  - apps/viewer/components/geometry-generator/engineering-preview-renderer.tsx
---

# Geometry Generator Framework

所有geometry generators由後端registry公開。Definition schema version 2的必填
`uiPlacements`指定建立入口，可選`home`、`management`、`templateGeometryLibrary`與
`flowInputPicker`；最後一項同時控制Flow Template Editor與Flow Instance Editor的geometry
input選擇器。Flow editor不得以generator id寫條件分支；新增generator只需在後端註冊
definition、validation、geometry builder與preview evaluator，並明確宣告入口。

HBM與DRAM只在Home提供catalog建立入口；flow input從Geometry DB選擇公版。SoC、VRM與DMY die出現在
Template Geometry library及兩種flow input選擇器。LSI另在Management提供catalog建立入口。
Management和Home的catalog入口共用`/geometry-generator?generatorId=<id>`靜態頁。

Template Geometry library與flow input picker沿用後端registry順序：Wafer carrier、Panel carrier、
LSI、SoC、DMY die、VRM、Frame、Substrate；套用flow input constraints後保留相對順序。

SoC generator v1由下而上提供Pass2、usg、elk與si四層的厚度及材料參數；VRM generator v1
提供`thickness`及`material`兩個參數。兩者使用8000 × 10000 um作為預覽基準footprint，
並以`box-rescale@1`在PnP時配合target region調整XY。兩者僅從flow editor的generator selector
使用；fixture catalog不提供SoC或VRM geometry。VRM生成的root container key為`vrm`。

DMY die generator v1的id為`wafer-dmy`，category為`die.wafer-dmy`，只有一層Si。
`si`分組提供`siThickness`與`siMaterial`，預設200 um與`si`，皆可編輯；厚度須為有限且非負
數值，材料須為非空字串並trim。厚度0仍保留唯一body。預覽基準footprint為8000 × 10000 um，
XYZ置中，root container key為`wafer-dmy`，唯一body key為`wafer-dmy.si`。透過`box-rescale@1`
配合PnP的矩形或多邊形target調整XY，保留厚度與材料。它僅出現在Template Geometry library
及Flow Template／Instance的geometry input選擇器，Home與Management不提供入口，fixture catalog
不提供DMY die geometry。wafer邊緣的放置位置、數量與形狀由既有flow／PnP設定；generator
不自動排列die，也不計算warpage。

Wafer carrier、Panel carrier與Frame generator皆為v1，只在Template Geometry library與
Flow Template／Instance的geometry input picker提供入口。尺寸與材料層分為Size與
Carrier／Tape兩個cards；所有尺寸單位為um，預設如下：

| Generator ID | 尺寸參數 | 厚度／材料參數 | Root key／body key |
| --- | --- | --- | --- |
| `wafer-carrier` | `diameter`: 300000 | `carrierThickness`: 775；`carrierMaterial`: `Si` | `carrier.wafer`／`carrier` |
| `panel-carrier` | `packageX`: 510000；`packageY`: 515000 | `carrierThickness`: 700；`carrierMaterial`: `glass` | `carrier.panel`／`carrier` |
| `frame` | `diameter`: 350000 | `tapeThickness`: 80；`tapeMaterial`: `tape` | `frame`／`frame` |

UI欄位名稱為Diameter、X、Y、Carrier thk、Carrier material、Tape thk與Tape material。
Category、icon與root key相同；entityType依序為`wafer`、`panel`、`frame`。
三者只產生一個root-direct body，XYZ置中；wafer與frame使用CylinderGeometry，panel使用
BoxGeometry。Frame只包含圓形膠帶，不包含外框。直徑與長寬須為有限正數；厚度須為有限
非負數，0仍保留body；數值欄位拒絕布林與字串。材料trim後不得為空。

三者使用共用Top View／Cross Section預覽，computed parameters提供`packageX`、`packageY`
與`totalThickness`。Wafer與frame使用`rigid@1`保留設定的圓形尺寸；panel使用`box-rescale@1`。
Carrier bond／debond及frame mount／demount沿用既有semantic keys；Define保存完整正規化的
versioned generator binding，重開可編輯，compile時重建geometry，不新增Geometry DB紀錄。
既有catalog fixtures保留。

LSI generator v1以`generation`參數選擇`gen1`、`gen2`或`gen2-bs-first`
（選單顯示`gen2 (bs-first)`），使用固定8000 × 10000 um
footprint。gen1由下往上為`Si`、`USG`、`FsPm0`；gen2由下往上為`DAF`、`BsPm0`、`Si`、
`USG`、`PrePm0`、`FsPm0`、`Fow`、`Si carrier`。gen2 (bs-first)由下往上為
`Micro bump (reflowed)`、`Si`、`USG`、`PrePm0`、`FsPm0`、`Fow`、`Si carrier`，
不產生DAF、BsPm0與BsVia0。所有層使用完整footprint並相貼堆疊，
XYZ置中，root key為`lsi`。各層使用body keys：`lsi.si`、`lsi.usg`、`lsi.fspm0`、
`lsi.daf`、`lsi.bspm0`、`lsi.prepm0`、`lsi.fow`、`lsi.si_carrier`；front/back vias
分別使用`lsi.fsvia0`、`lsi.bsvia0`。只標記該世代存在的features，零厚度仍保留key。
LSI DAF/carrier keys不作為通用`daf`／`carrier`的別名。

每層提供`<prefix>Material`與`<prefix>Thickness`，全部可編輯，預設如下：

| Layer | Prefix | Material | Thickness (um) |
| --- | --- | --- | --- |
| Si | `si` | `Si` | 200 |
| USG | `usg` | `usg` | 15.5 |
| FsPm0 | `fsPm0` | `lsi_top_molding` | 26 |
| DAF | `daf` | `DAF` | 10 |
| BsPm0 | `bsPm0` | `Mat_MCA7UUU0P1` | 15 |
| PrePm0 | `prePm0` | `Mat_PIBL301UUU0P1` | 15 |
| Fow | `fow` | `Fow` | 10 |
| Si carrier | `siCarrier` | `Si` | 200 |

DAF、Fow與Si carrier預設為暫定值。gen1總厚度預設241.5 um，gen2預設491.5 um；
gen2 (bs-first)預設494.5 um。`totalThickness`加總材料層厚及bs-first的bump高度，
不重複加入via高度。厚度0仍保留body，負值或非有限數值無效。

Micro bump位於`root.bumps`，使用完整footprint的Box density region，ID為
`bump:lsi-micro-bump`，上表面貼齊Si下表面，方向固定`-z`，`stage`固定`reflowed`。
其欄位只在gen2 (bs-first)顯示：`microBumpMaterial`預設`Cu/Ni/SnAg`、
`microBumpThickness`（Height）預設28 um、`microBumpDensity`預設42%、
`microBumpKoz`（KOZ）預設0 um。材料須非空並trim；高度與KOZ須有限且非負；
密度為inclusive 0–100%。高度0仍保留bump。

三種結構皆提供`fsVia0Material`、`fsVia0Thickness`、`fsVia0Density`；原gen2另提供`bsVia0*`。
Via使用完整footprint的Box density region，與bodies位於同一root scope，不建立個別via陣列。
Height單位um，正面三種結構共用預設26，背面預設15；材料皆預設`Cu`、密度皆預設50%。
所有值可獨立編輯，材料須非空並trim，密度為inclusive 0–100%，`koz`固定0。
FsVia0由USG上表面向`+z`延伸，gen1高度不得超過FsPm0厚度，兩種gen2不得超過PrePm0＋FsPm0。
BsVia0由Si下表面向`-z`延伸，高度不得超過BsPm0。高度須有限且非負，0仍保留via。
修改層厚後重新驗證，超出上限在對應Height欄位顯示錯誤，不自動截短。

專用欄位依`visibleWhen`隱藏；PrePm0、Fow與Si carrier在兩種gen2共用。
切換世代保留草稿，送出與正規化配方只保存當前世代參數。
LSI從flow editor的generator selector及Management的共用catalog頁面使用，生成geometry使用
`box-rescale@1`，可將所有body、via與bump共同調整為矩形或多邊形target footprint；fixture catalog
不提供LSI geometry。本次直接修改v1，舊`layer1*`至`layer4*`、`lsiTopMolding*`與`bsmc*`
參數不再接受，不提供遷移或相容處理。

`GET /api/geometry-generators`提供id/version、`uiPlacements`、label/icon、default parameters、通用
`ParameterDefinition[]`、optional ordered `parameterGroups`與adaptation contract。前端依definition
渲染parameter control及分組；沒有groups時維持單一flat parameter card。修改值後debounce呼叫
`POST /api/geometry-generators/{id}/preview`。編輯舊instance的配方時使用
`GET /api/geometry-generators/{id}/versions/{version}`取得指定版本definition。

Generator parameter definition可另外提供`visibleWhen: { parameterId, equals }`或
`visibleWhen: { parameterId, in: [...] }`，兩個operator互斥且必須擇一，`in`不得為空。
此條件以同一definition中top-level scalar select的目前值做嚴格相等或集合成員比較；未提供條件的欄位永遠
顯示。條件由通用generator dialog評估，並將不可見欄位從preview request排除；編輯期間
保留不可見欄位的草稿值以便切回。後端仍依`generation`獨立驗證，正規化配方只包含當前
gen所需欄位，不能依賴前端隱藏來保證資料正確。沒有可見欄位的group不顯示。

Preview response包含normalized/computed parameters、validation errors、geometry hash、opaque
`previewToken`、download JSON與versioned engineering preview document。前端只負責generic CAD
renderer，支援views、rectangle、polygon、circle、dimensions與semantic roles；shape與engineering
dimensions由後端決定。Catalog Save使用`POST /api/geometry-materializations`加preview token；
flow-input Define直接保存最後有效preview回傳的normalized parameters作為generator binding。

HBM/DRAM目前在Top View提供overall與core die X/Y dimensions，Cross Section提供total與core die
thickness。Renderer依dimension axis各自配置callout offset，新增horizontal或vertical dimension
不得使另一axis的label產生不必要位移。

HBM與DRAM的version 2 generator都允許最上層core die使用獨立厚度。HBM總厚度由完整stack自動
衍生，molding與top core die頂面齊平；DRAM則以最終package thickness反推top molding，且其最終
厚度包含既有SBT substrate。DRAM substrate layer結構與計算不因v2改變。

Generator parameter editor只放dimensions、materials與其他結構參數；geometry `dim`固定由
package X/Y與total thickness產生。Name、Vendor、Type 1與Type 2只在使用者按Save後的catalog
metadata dialog收集，optional欄位trim後為空時不寫入GeometryEntity。

### Substrate

`substrate@1` 在 Process Flow Editor 的 Geometry library 和相容的 flow input 來源選單提供。
載板 XY 以原點為中心，頂面在 Z=0。組裝時以 Substrate 為 PnP 的 `main_geometry`，
將 CoW 放到載板頂面，目標區域與填入的 CoW 投影對齊。

`layers` 透過 manifest 的 `editorLayout: substrateLayerTable` 選用層表。輸入
`(x, n, y)` 後，層表由 Top SR 排到 Bottom SR。上下側可各設定 0 個以上的 D，
每側 L 比 D 多一層。中間的 n 包含鄰接的兩個 L，SLC-Single 固定為 2，MLC-Single
支援從 4 開始的偶數，MLC-Dual 固定為 6。Dual 中間區段由上而下為
`P → UC1 → Core 1 → UC2 → P → LC1 → Core 2 → LC2 → P`。所有列填正厚度，
L、UC、LC 同時填 0–100% 的 Cu 密度。可調整 Solder Mask、Buildup Dielectric、
Prepreg 與 Core 材料。

載板尺寸、CoW 尺寸與 CoW 中心偏移各將 X/Y 放在同一列。CoW 尺寸和中心偏移定義內側
密度區域，剩餘面積使用外側密度。SLC 的 PTH 貫穿 core。
MLC 的 Stack 貫穿兩側 SR 外表面，Core-only 貫穿最上方 core 頂面至最下方 core 底面。
預覽顯示 CoW 投影、穿過 CoW 中心的 XZ 剖面、總厚度及 PTH 跨度。Substrate 的預覽與
驗證訊息在寬視窗顯示於表單右側，窄視窗排在表單後方。欄位錯誤以標記及驗證摘要顯示，
避免輸入期間移動表單。層數暫時無效時保留最近一次有效的層表。透過 Define 或
Apply changes 保存目前有效預覽的版本與參數。

### 共用編輯流程

共用層負責modal lifecycle、catalog metadata save UI、兩種action mode與Define result contract：

| Mode | Actions | Persistence |
| --- | --- | --- |
| `catalog` | Generate JSON、Save to DB | Save明確建立immutable GeometryEntity。 |
| `flowInput` | Define | 回傳versioned generator binding及當次preview geometry；不寫DB。 |

Define result必須包含suggested flow input name、generator binding與當次preview geometry。
Flow input picker對每個generator ID只顯示一個manifest label入口，將目前可續編來源與符合
input constraints的generators合併，保留registry順序及`flowInputPicker`顯示限制。
目前binding為同ID的generator時，呼叫端查詢保存版本的definition並傳入saved parameters，
不依賴resolved preview geometry是否成功。未設定、catalog來源或選擇其他generator時使用
所選definition的defaults；不提供獨立的Edit current recipe或重設入口。

共用 `geometry-generator-editor` 提供 `GeometryGeneratorEditorContent`，由 catalog page、
新 input 建立入口及既有 flow input 編輯器直接使用同一份編輯主體。預設依序顯示工程預覽、
validation、入口專屬回饋與參數表單，預覽 views 在 1024px 起雙欄、窄視窗單欄。
呼叫端持有參數與 debounced preview hook 狀態，透過 props 傳入，不因共用內容重複請求。
Catalog 保存／下載回饋放在參數前，flow 的 Advanced settings 接在參數後；各入口保留
原 dialog／page、操作按鈕、Define result 及保存契約。
Preview 只接受對應目前 generator/version/parameters 的結果；過期或取消的 request 不可更新
畫面或重新允許送出。網路失敗顯示 Retry preview，無效參數保留 field errors。

Flow 中既有 input 使用單一 GeometryInputEditorDialog：開啟即讀取保存版本與參數，
直接使用上述各 Generator 的共用編輯版面。來源選擇是同一 dialog 的內容頁，
查詢保存版本時停用來源選取；取消、關閉、卸載與切換來源後忽略過期回應。失敗留在
該頁提供 Retry／Change source，不回退新版。參數、來源與 input 設定先暫存，只有
Apply changes 才寫回 flow；Cancel／Close／Escape／背景點擊放棄。只有 input metadata
改變時保留原 binding；修改參數時使用當次有效 preview 的 normalized parameters。
Backend 仍驗證輸入，不可由前端另算 geometry。完整互動見 Flow Editor 的 UI-FLOW-013–017。

Catalog geometry immutable。Generator binding是獨立於catalog的配方；後續instance save
保存完整正規化參數，compile時產生structure，不建立新catalog snapshot。
