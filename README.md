# Process Flow

Process Flow 是 local-first 的半導體製程建模 PoC。它以 ProcessFlow 保存自有 topology 與各站候選 recipes，另有可重用的 process step、未完成的 FlowDraft 與 geometry catalog，
再由 compiler 產生可執行 plan，交給 kernel、CAD 與 mesher 處理。

## Repository 結構

| 位置 | 職責 |
| --- | --- |
| `apps/viewer` | Next.js static UI、editor working state、HTTP client、SVG 結構剖面與獨立 3D viewer。 |
| `apps/api` | FastAPI、Pydantic boundary、SQLite repository、draft transaction、preview/export orchestration。 |
| `packages/kernel-py` | Geometry domain、graph/configuration validation、compile 與 process-step execution；不存取 HTTP 或 SQLite。 |
| `packages/process-step-py` | `process_flow_steps.<program>` 的實際 process operations 與製程專屬 schematic presenters。 |
| `packages/geometry_generators` | 可獨立安裝的 versioned geometry generators、manifest、registry、工程預覽與 component presenters。 |
| `packages/schematic-py` | Schematic 純資料契約、registry、共用 composer 與圖形／厚度佈局工具。 |
| `packages/mesh-control-py` | Python 定義的 mesh control sets 與 HBM 範例。 |
| `packages/cad-py` | GeometryStructure 到 GLB 的轉換。 |
| `docs` | Target contract、現行架構、UI 規格、操作手冊與 conformance ledger。 |

系統邊界與 dependency direction 見
[系統架構總覽](docs/architecture/system-overview.md)。

## 文件入口

所有文件從 [docs/README.md](docs/README.md) 開始閱讀。最重要的入口是：

- [核心資料模型](docs/data-model.md)：唯一的 Process Flow normative data contract。
- [UI 規格](docs/ui/README.md)：design system、screen、component、state 與 acceptance case。
- [Target contract 實作對照](docs/conformance.md)：target 與現行程式的唯一差異台帳。
- [本機開發與操作](docs/operations/local-development.md)：完整安裝、啟動、環境變數與疑難排解。

## 最短啟動流程

Python 3.11+ 與 Node.js 18.17+ 是最低基線。2D／3D mesh、Standard V1 translation、CDB
export 與 optional mesh visualization 由獨立的
[`mesher`](https://github.com/henry861010/mesher) repository 管理；目前整合固定在 commit
`ccbbbaee1ed2a089544973f056132e87c30184a3`（含 UF 合法共點與 normalization 拓樸保護）。完整 dependency 與平台注意事項請依
[本機開發手冊](docs/operations/local-development.md)；以下命令從 repository root 執行：

```bash
python3 -m venv venv
git -C /absolute/path/to/mesher checkout ccbbbaee1ed2a089544973f056132e87c30184a3
venv/bin/pip install -e packages/kernel-py
venv/bin/pip install -e '/absolute/path/to/mesher[process-flow,visualization]'
venv/bin/pip install \
  -e packages/process-step-py \
  -e packages/geometry_generators \
  -e packages/schematic-py \
  -e packages/mesh-control-py \
  -e packages/cad-py \
  -e 'apps/api[test]'
```

不要使用沒有 local path 的 `pip install mesher`；PyPI 上的同名 distribution 是另一個
專案。API metadata 要求 `mesher[process-flow]==0.2.1`，local checkout 必須先安裝在同一個
Python environment。

本機預設使用假 SSO。首次啟動 Viewer 前，先在 `apps/viewer` 執行 `npm ci`。從 repository root 開三個終端機，各執行一行。

```bash
bash scripts/run_local_sso.sh mock
bash scripts/run_local_sso.sh api
bash scripts/run_local_sso.sh viewer
```

開啟 `http://localhost:3000`，選 **Sign in** 後可用合成帳號登入。 [本機假 SSO 啟動步驟](docs/architecture/sso-development-handoff.md#在本機跑假-sso)

## 驗證

```bash
venv/bin/python -m unittest discover -s /absolute/path/to/mesher/tests -v
venv/bin/python -m unittest packages/kernel-py/tests/test_kernel.py
venv/bin/python -m unittest discover -s packages/mesh-control-py/tests
venv/bin/python -m unittest discover -s packages/geometry_generators/tests
venv/bin/python -m unittest discover -s packages/schematic-py/tests
venv/bin/python -m unittest discover apps/api/tests
venv/bin/python scripts/check_docs.py
venv/bin/python scripts/check_golden_example.py
cd apps/viewer && npm run build
```

`check_golden_example.py` 會從 `docs/data-model.md` 擷取 canonical PnP example，實際通過
Pydantic、graph validator、compiler 與 kernel execution。

## Security 邊界

工作台與業務 API 都要求登入。目前登入帳號可以執行重設及匯出，匯出可寫入或取代 API 主機上的檔案。開發用假 SSO 限於 loopback，正式部署須設定公司身分提供者。 [SSO 開發交接](docs/architecture/sso-development-handoff.md)
