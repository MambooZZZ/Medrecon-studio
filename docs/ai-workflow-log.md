# AI 协作工作日志

格式：任务 → 提示词要点 → 产出 → 发现的问题 → 修正 → 测试证据

---

## 2026-12-20 · 架构蓝图 v2.5 封版

- **任务**：结束双会话交叉评审，把架构蓝图收敛封版并存入仓库。
- **提示词要点**：审阅 v2.4 → 检查评审者偏差 → 只做减法、修复不增加复杂度的缺陷 → 输出定稿。
- **产出**：`docs/architecture.md`（v2.5）、`AGENTS.md`、`.gitattributes`、`.gitignore`。
- **发现的问题**：v2.2 → v2.4 的评审过程中，修补措施不断叠加（`dispatched_at`、Redis 取消键、异步报告任务等），新增了很多组件间的交互；`morph_lcc` 默认去边界会删掉体部掩码；NiiVue 全局最近邻插值会让背景 CT 出现锯齿。
- **修正**：删除 `dispatched_at` 和 QUEUED 自动重发；取消状态只存 PG；算子层不再使用 SimpleITK；报告改为同步生成；一次上传只对应一个 Volume；修正预设、NiiVue 用法和若干安全底线。
- **测试证据**：暂无（文档阶段）。下一步是第 1 周 Day 1–2 的离线几何实验与黄金测试，用来验证蓝图中的坐标假设。

## 2026-12-20 · 第 1 周 Day 1–2 离线几何验证实验

- **任务**：搭建 `engine/` 最小骨架，实现确定性 NIfTI / `SPACE=RAS` STL 读写、按轴预览降采样与 Marching Cubes 几何转换，完成黄金几何单测与 `CT-chest.nrrd` 离线坐标实验。
- **提示词要点**：开始第 1 周 Day 1–2 的离线几何实验阶段任务。
- **产出**：`engine/pyproject.toml`、`engine/medrecon_engine/core/{exceptions,types,io,preview,geometry}.py`、`engine/tests/fixtures/synthetic.py`、`engine/tests/test_geometry_golden.py`、`scripts/spike_coords.py`、`scripts/spike_viewer.html`、`docs/adr/002-ras-coordinates.md`。
- **发现的问题**：
  1. 初次运行单测时，`nib.load()` 回读 `save_nifti_deterministic` 写出的文件，内存 `img.header.get_slope_inter()` 返回 `(None, None)` 而非 `(1.0, 0.0)`；经字节级核查确认 `to_file_map` 已在磁盘头 `[112:120]` 写入 `(1.0, 0.0)`，是 `nibabel 5.5` 回读时将缩放移入 `img.dataobj.slope/inter` 的正常行为。
  2. `CT-chest.nrrd` 实测 `hu_min = -3024.0`（圆形视野填充），印证 v2.5 肺部预设移除前置 `hu_clip[-1024, 600]` 的决策正确。
  3. 未经形态学清洗的原始阈值（`>= 300 HU`）骨网格虽 `is_winding_consistent = True`，但因 `body_count = 1074` 及噪声非流形接触导致 `is_watertight_before = False`（`abs_volume_cm3 = 517.8516` vs 掩码体素体积 `536.5328 cm³`）。
  4. `scikit-image 0.26.0` 在 `numpy 2.5.5` 下产生 52 条内部 `ar.shape = ...` 弃用警告（来自第三方库内部，不影响结果）。
- **修正**：更新 `test_save_nifti_deterministic_and_int16_safety` 同时断言磁盘二进制头字节 `[112:120] == (1.0, 0.0)` 与 `img.dataobj.slope/inter == (1.0, 0.0)`。
- **测试证据**：
  - `.\.venv\Scripts\python.exe -m pytest engine/tests -v`：`8 passed, 52 warnings in 2.94s`。
  - `.\.venv\Scripts\python.exe scripts/spike_coords.py`：退出码 `0`；`CT-chest.nrrd` SHA-256 校验通过；`raw` `[512,512,139]`（RAS，35.82 MB）→ `preview` `[256,256,139]`（9.17 MB，`center_error_mm=0.0`）；`bone_mesh.stl` `1,304,500 → 299,998` 面（15.00 MB），`bbox_max_deviation_mm=1.7065 mm`（`< 2.5 mm`），STL 头 `MedRecon binary STL SPACE=RAS` 验证通过。
  - 待用户人工在 NiiVue 与 3D Slicer 完成目视重合截图确认后再打标签 `phase1-geometry`。

## 2026-12-20 · 第 1 周 Day 1–2 目视核对验收与 NiiVue 细节修正

- **任务**：比对用户上传的 NiiVue 与 3D Slicer 5.12.4 截图，修正 NiiVue 0.46 API 细节，归档截图并打封版标签 `phase1-geometry`。
- **提示词要点**：对比截图 → 执行收尾。
- **产出**：`docs/assets/week1-niivue-ctchest.jpg`、`docs/assets/week1-slicer-ctchest.jpg`；更新 `scripts/spike_viewer.html`、`docs/adr/002-ras-coordinates.md`、`AGENTS.md` §5。
- **发现的问题**：
  1. `spike_viewer.html` 误向 `nv.setColormapLabel` 传整数索引 `1`，导致 NiiVue 0.46 未渲染红色离散掩码层。
  2. NiiVue 默认 `meshThicknessOn2D = Infinity`，导致 2D 切片全深度叠加整副 3D 胸廓网格。
  3. NiiVue 默认神经学视角与 3D Slicer 默认放射学视角左右镜像相反（解剖位置实际一致，心尖与左胸壁电极片均在患者左侧）。
  4. `data.mm` 为 `Float32Array`，`.map(v => v.toFixed(2))` 被强转回浮点数显示长小数。
- **修正**：改为 `nv.volumes[1].setColormapLabel(...)` 并在 `loadVolumes` 项内传入 `colormapLabel`；设置 `setMeshThicknessOn2D(2.0)` 与 `opts.meshThicknessOn2D = 2.0`；开启 `setRadiologicalConvention(true)`；改用 `Array.from(data.mm, ...)`；将上述 NiiVue 0.46 规则沉淀至 `ADR-002` 与 `AGENTS.md` §5。
- **测试证据**：
  - 截图核对：NiiVue 与 3D Slicer 5.12.4 下 `raw.preview.nii.gz` 与 `SPACE=RAS` `bone_mesh.stl` 头脚/前后/左右解剖方向一致、贴合紧密、无 X/Y 翻转。
  - `pytest engine/tests -v`：`8 passed, 52 warnings in 2.84s`。



## 2026-12-21 · 第 1 周 Day 3–7 最小全栈主干

- **任务**：按方案 A（Windows 宿主机跑 FastAPI/Vite + Docker Desktop WSL2 后端跑 PG/Redis/Workers）打通最小全栈垂直切片：基础设施、8 张核心表迁移、Argon2id/JWT/RBAC、`StorageBackend`、`q_compute` 异步 NRRD/NIfTI 入库、种子脚本与最小前端 NiiVue 预览闭环。
- **提示词要点**：对齐 Day 3–7 目录结构、容器方案与验收标准后，确认 Docker 就绪并执行 Day 3–7。
- **产出**：
  - `engine/medrecon_engine/deid/{__init__,ingest}.py`、`engine/tests/test_ingest.py`；
  - `.env.example`、`datasets/manifest.yaml`、`deploy/{docker-compose.dev.yml,Dockerfile.backend,Dockerfile.worker}`；
  - `backend/`（`pyproject.toml`、`alembic/` 8 张表迁移 `0001_initial_schema.py`、`app/core/*`、`app/models/*`、`app/schemas/*`、`app/services/*`、`app/api/v1/*`、`app/workers/*`、`tests/*`）；
  - `scripts/{seed_users,seed_datasets}.py`；
  - `frontend/`（Vite + React + TS + TanStack Query + `@niivue/niivue` 0.46 + `openapi-typescript` 自动生成的 `src/api/schema.d.ts`）。
- **发现的问题**：
  1. BuildKit 首次拉取 `python:3.12-slim` 元数据时 `auth.docker.io` 超时。
  2. `backend/tests/test_storage.py` 捕获到 `PurePosixPath("volumes/./raw.nii.gz").parts` 自动折叠 `.` 导致未拦截。
  3. Starlette 弃用警告：`HTTP_413_REQUEST_ENTITY_TOO_LARGE` 建议改为 `HTTP_413_CONTENT_TOO_LARGE`。
  4. `@niivue/niivue` 0.46 中 `onLocationChange` 为实例属性而非 `NVConfigOptions` 选项；且 `data.mm` 为 4 元齐次向量 `[x, y, z, 1]`，导致十字线多显示了第 4 项 `1.00`。
  5. 前端开发模式 React 18 `StrictMode` 双次挂载导致初次进入详情页触发 2 次并发 `/preview` 请求（之后无轮询重拉）。
- **修正**：
  1. 先 `docker pull python:3.12-slim` 再执行 `docker compose up -d --build` 成功。
  2. `normalize_storage_key` 改为 `posix.split("/")` 严格校验并移除多余导入；状态码更新为 `HTTP_413_CONTENT_TOO_LARGE`；同步重建 `worker_default` / `worker_compute` 镜像。
  3. `NiiVuePreview.tsx` 将 `onLocationChange` 挂到实例属性，并对 `d.mm` 取 `slice(0, 3)` 后经 `Array.from` 格式化为两位小数。
- **测试证据**：
  - `pytest engine/tests -v`：`12 passed, 52 warnings in 8.65s`。
  - `alembic upgrade head`：8 张表及部分唯一索引创建完成；非 root `uid=1000(appuser)` 对 `/data/.tmp` 写入探针通过。
  - `pytest backend/tests -v`（真实 `medrecon_test` PG）：`15 passed, 1 warning in 4.70s`。
  - `scripts/seed_users.py` 与 `scripts/seed_datasets.py` 两次幂等复跑通过；真实 Docker `worker_compute` 完成 `CT-chest.nrrd` 入库（`READY`、`CT-1F3BB852-1DC3`、`shape=[512, 512, 139]`、`hu_valid=True`）。
  - `GET /api/v1/healthz`：`{"status":"ok","checks":{"postgres":"ok","redis":"ok","storage":"ok"}}`。
  - `frontend`：`openapi-typescript` 生成 `src/api/schema.d.ts`；`npm run typecheck && npm run build` 退出码 `0`。
  - 浏览器端到端验收：`admin` 登录 → `/volumes` 可见 `CT-1F3BB852-1DC3 (READY)` 与写操作按钮 → `/volumes/:id` NiiVue 渲染三视图并显示 `预览加载完成（RAS+ 放射学视角）`、肺窗切换正常、零控制台错误、无轮询重拉 `/preview` → `reviewer` 登录隐藏上传与删除按钮；后端 `reviewer` 上传校验返回 `403 FORBIDDEN`。
