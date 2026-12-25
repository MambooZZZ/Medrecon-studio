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

## 2026-12-21 · 第 2 周：9 个 Must 算子、2 套预设、离线 CLI 与 DAG 调度引擎

- **任务**：对齐 `docs/srs.md`（v1.1，严守 `v1.0-Core` 8 张表零新增表/字段/Redis 键）后，完成第 2 周全部算子内核、离线 CLI、2 套分支汇合预设、`dag_compiler`、`cache_resolver`、PG 行锁 `advance_run`、`execute_node`（二次锁防僵尸）与真实 PG/Redis + Docker 双队列验收。
- **提示词要点**：规划第 2 周 → 对齐 `docs/srs.md` 范围（先完成 `v1.0-Core`，后续 ADR-006 叠加 `v1.0-Full`）→ 执行第 2 周。
- **产出**：
  - `engine/medrecon_engine/core/{metrics,registry,dag}.py`、`operators/{preprocess,segment,reconstruct,mesh}.py`（9 个 Must 算子，纯 `nibabel/scipy/skimage/trimesh`，中文 Pydantic Schema 与物理单位）、`presets.py`、`cli.py`、`__main__.py`；
  - `engine/tests/{test_operators,test_dag_and_cli}.py`；
  - `backend/app/schemas/pipeline.py`、`services/{dag_compiler,cache_resolver,orchestrator,template_service,run_service}.py`、`workers/tasks_compute.py`、更新 `workers/{celery_app,tasks_orchestrate}.py`、`api/v1/{operators,templates,runs}.py`、更新 `router.py` 与 `main.py` 启动对账；
  - `scripts/seed_presets.py`、`backend/tests/test_orchestrator_integration.py`；
  - 刷新 `frontend/src/api/schema.d.ts`（含 `/operators`、`/templates`、`/runs`）。
- **发现的问题**：
  1. `test_hu_clip_and_denoise` 测试夹具中单点脉冲值被下一行切片覆盖，且预期值误未计入中值滤波消除角落孤立点。
  2. `run_service.create_run` 批量插入 `NodeExecution` 前缺少 `db.flush()`，触发 `psycopg` 外键顺序报错。
  3. **关键并发缺陷（真实 Docker 双 Worker E2E 捕获）**：`advance_run_tx` 先锁 `pipeline_runs` 再锁 `node_executions`，而 `execute_node` 先锁 `node_executions` 再锁 `pipeline_runs`，并发时触发 PostgreSQL `DeadlockDetected`。
- **修正**：
  1. 修正测试夹具赋值顺序与孤立点消除断言。
  2. `create_run` 在 `db.add(run)` 后增加 `db.flush()`。
  3. 统一全局行锁顺序为 **始终先锁 `pipeline_runs`，再锁 `node_executions`**（覆盖 `tasks_compute.py` 认领锁、提交二次锁、`_finish_node_if_running` 以及 `orchestrator.py` `_mark_node_dispatch_failed`），重建并重启双 Worker 镜像。
- **测试证据**：
  - `pytest engine/tests -v`：`21 passed, 53 warnings in 6.52s`（含分层卫生检查确认零 `SimpleITK`/Web/DB 导入）。
  - `CT-chest.nrrd` 离线 CLI 实测：`ct_bone_recon` **43.54 s**（`bone_clean=373.1571 cm³`，`617,238 → 300,000` 面）；`ct_lung_recon` **32.33 s**（`lung_clean=6502.5294 cm³`，`943,206 → 300,000` 面），均满足 SRS `< 90 s` 目标。
  - `pytest backend/tests -v`（真实 `medrecon_test` PG + Redis）：`20 passed, 50 warnings in 9.65s`（覆盖并发汇聚不重派、缓存命中与物理文件删除失效、`SKIPPED` 传播、Broker 投递失败、30s Redis 节流、`RUNNING` 超时对账与晚到僵尸 Worker 二次锁丢弃）。
  - `scripts/seed_presets.py` 两次幂等复跑：`created=2` → `skipped=2`。
  - 真实 Docker 双队列端到端实跑（死锁修复后零异常）：`RUN1` 全量 `ct_bone_recon` **`SUCCEEDED`（56.70 s）**；`RUN2` 仅改 `smooth_1.iterations` `10 → 15`，**`SUCCEEDED`（7.27 s）**，7/9 上游节点 `cache_hit=True, duration_ms=0`。
  - `frontend`：`npm run gen:api && npm run typecheck` 退出码 `0`。

## 2026-12-21 · 第 3 周：前端编排工作台与三维阅片器

- **任务**：在 `frontend/` 内落地 React Flow DAG 编排器、`@rjsf/core` 动态参数表单、1 秒轮询、NiiVue 0.46 完整图层协调（`syncViewerLayers`）、几何指标面板与鉴权文件下载、以及 RBAC 路由/操作守卫（严守 `v1.0-Core`，零改动后端/数据库/Redis）。
- **提示词要点**：先读基线文档并输出计划确认页面路由与组件拆分 → 确认后实施 → 通过 `npm run typecheck && npm run build` 与真实浏览器端到端验收（骨骼/肺部模板、同坐标叠加、清空无残留、改 `smooth` 迭代次数 0 ms 缓存命中、`reviewer` 403 只读拦截）并打标 `week3-frontend`。
- **产出**：
  - 依赖与客户端：`frontend/package.json`（新增 `@xyflow/react@^12.3.5`、`@rjsf/core@^5.24.0`、`@rjsf/utils@^5.24.0`、`@rjsf/validator-ajv8@^5.24.0`）、`src/api/client.ts`（复用 `schema.d.ts` 导出第 2 周全部类型并新增 `downloadArtifactFile`）；
  - RBAC：`src/features/auth/{AuthContext,ProtectedRoute}.tsx`（`canWriteRole` 辅助与 `allowedRoles` 403 拦截态）；
  - 编排与轮询：`src/features/pipeline/{types,schemaAdapter,dagValidation,DagNodes,DagCanvas,OperatorPalette,NodeParamForm,SaveTemplateModal,useRunPolling}.ts(x)`；
  - 阅片与指标：`src/features/viewer/{syncViewerLayers,NiiVueViewer,NiiVuePreview,MetricsPanel}.ts(x)`；
  - 页面与样式：`src/pages/{WorkbenchPage,RunsPage,RunDetailPage}.tsx`、增强 `VolumesPage.tsx` / `VolumeDetailPage.tsx` / `App.tsx` / `index.css`。
- **发现的问题**：
  1. 首次 `tsc --noEmit` 报错：NiiVue 0.46 `ColorMap` 类型要求包含索引数组字段 `I: number[]`。
  2. 浏览器 E2E 流程 C（肺部模板）捕获真实竞态体验缺陷：`RunDetailPage` 原先在 1 s 轮询期间只要出现首个掩码/网格产物就锁定默认图层，导致提前选中中间产物 `air_thresh.mask`（25045.12 cm³）与 `mc_1.mesh`，而非最终的 `lung_clean.mask` 与 `export_1.mesh`（骨骼重跑 Run 2 也受此影响选中了 `mc_1.mesh`）。
  3. 只读 DAG 监控画布（高度 `300px`）右下角 `MiniMap` 遮挡了末尾的 `smooth_1` 与 `export_1` 节点。
- **修正**：
  1. 在 `DiscreteLabelColormap` 补齐 `I: [0, 1]` 并直接调用 `nv.volumes[1].setColormapLabel(preset.cmap)`（去除不安全强转）。
  2. 调整 `RunDetailPage` 自动默认图层策略：背景 CT 立即就绪，最终掩码与 STL 网格仅在 Run 进入终态后自动锁定最新终产物（避免轮询期间重复下载或选错中间节点）。
  3. 为 `DagCanvas` 新增 `showMiniMap`（默认跟随 `editable`），在 `RunDetailPage` 只读画布关闭 `MiniMap`。
- **测试证据**：
  - `npm run typecheck && npm run build`：修复前后均退出码 `0`（`vite build` 生成 `dist/assets/index-C1LJ7cvj.js`、`index-7AWyafjC.css`）。
  - 真实混合环境（Host FastAPI `:8000` + Vite `:5173` + Docker PG/Redis/双 Worker）浏览器端到端验收（`0` 控制台/WebGL 错误、`0` 异常 4xx/5xx 请求）：
    - **流程 A（工作台与骨骼预设 Run 1 `172ae9dc`）**：`ct_bone_recon v1` 10 节点完整呈现，`upper_hu` 可空字段规整为单一可选数字框（无 `Option 1/2`）；保存 `ct_bone_custom` 递增发布 `v1 → v2`；触发重建实时 1 s 轮询收敛 `已完成`（9/9 缓存命中 0 ms）并自动停询（终态后无多余 `/preview` 重拉）；NiiVue 同坐标渲染平滑 CT + 离散红膜掩码 + `SPACE=RAS` STL（`373.16 cm³`、`617,238 → 300,000` 面、`2178.3 cm²`）；点选 `denoise_1` 清空 3D 网格无残留；切 `翠绿` 配色无报错；鉴权下载 `export_1_mesh_98508534.stl`（14.31 MB）成功。
    - **流程 B（改参重跑 Run 2 `2c2e1aac`）**：从 Run 1「载入工作台改参再跑」，仅将 `smooth_1.iterations` `10 → 18`；`7/9` 前序节点 `缓存命中 · 0 ms`，`smooth_1`（2.46 s）与 `export_1`（2.69 s）重算，总耗时 8.20 s，最终 `export_1.mesh` 表面积 `1927.6 cm²`（较 10 次迭代 `2178.3 cm²` 更平滑）。
    - **流程 C（肺部预设 Run 3 `53e3b964`）**：`39.97 s` 收敛 `已完成`；修复后复核默认自动选中 `lung_clean.mask`（`6502.53 cm³`，`4,482,835 体素`，与第 2 周离线 CLI `6502.5294 cm³` 一致）与 `export_1.mesh`（`943,206 → 300,000` 面、`4122.0 cm²`），只读 DAG 末尾节点无遮挡。
    - **流程 D（RBAC 只读守卫）**：`reviewer` 登录后顶栏隐藏「编排工作台」，直访 `/workbench` 展示 `403 · 无权访问`；`/runs` 与 `/runs/172ae9dc` 隐藏新建/删除/「载入工作台改参再跑」，但阅片、指标与鉴权下载正常。

## 2026-12-21 · 前端视觉与交互重构（现代医院平台风格）

- **任务**：对齐视觉方向后，将第 3 周工程验证版界面升级为「清爽医疗浅色业务壳 + 专业深炭灰诊断视口」，技术栈引入 Tailwind CSS v4 + `lucide-react` + 定制轻量医疗风组件与 `@rjsf/core` 自定义表单模板（零改动后端/DB/Redis 及医学渲染核心逻辑）。
- **提示词要点**：用户反馈原页面偏测试原型 → 对齐三大选型（现代医院平台明暗分区 / Tailwind + `lucide-react` / 第 4 周前完成重构）→ 执行并截图验收。
- **产出**：
  - 样式与依赖：`frontend/package.json`（新增 `tailwindcss@^4.1.0`、`@tailwindcss/vite@^4.1.0`、`lucide-react@^0.475.0`）、`vite.config.ts`、`src/index.css`；
  - 轻量基础组件：`src/components/ui/{Button,Badge,Card,EmptyState}.tsx`；
  - 页面与组件升级：双栏临床登录页 `LoginPage.tsx`、粘性白底导航栏 `App.tsx`、白底 403 守卫 `ProtectedRoute.tsx`、含 KPI 卡与即时筛选的 `VolumesPage.tsx`、摘要卡 `VolumeDetailPage.tsx`、定制 RJSF 浅色表单模板 `NodeParamForm.tsx`、分类色条诊断节点 `DagNodes.tsx`、浅色 `OperatorPalette.tsx` / `SaveTemplateModal.tsx` / `WorkbenchPage.tsx`、深炭灰 `NiiVueViewer.tsx`、白底 `MetricsPanel.tsx` / `RunsPage.tsx` / `RunDetailPage.tsx`。
- **发现的问题**：
  1. 截图巡检发现登录页左侧大标题末尾「平台」孤字换行。
  2. 阅片图层选择条在 1440px 宽屏下「STL 网格」下拉折至第二行。
- **修正**：
  1. 调整 `LoginPage` 标题字号与显式换行，保持两行均衡排版。
  2. 收紧 `RunDetailPage` 图层控制条文案与宽度（`默认全览` + `背景 / 掩码 / 网格`），保持单行齐平。
- **测试证据**：
  - `npm run typecheck && npm run build`：退出码 `0`（`index-DAZdEQhm.css`、`index-bRpnDECY.js` 及最终微调后复跑通过）。
  - 真实浏览器（`1440×900`）7 页视觉与功能巡检（`0` 控制台/WebGL 错误、`0` 异常 4xx/5xx 请求）：确认 `/login`、`/volumes`、`/workbench`（含 `bone_thresh.upper_hu` 可空输入框与 `smooth_1` 自定义表单）、`/runs`、骨骼 Run 1（`373.16 cm³`）、肺部 Run 3（`6502.53 cm³`）以及 `reviewer` 访问 `/workbench` 的白底 403 拦截卡片全部排版协调、NiiVue 画布正常（`857.2 × 471.01 px`）。


## 2026-12-21 · v3.0 成熟医院平台设计方案大改与全套工程文档补全

- **任务**：复盘第 3 周完成后系统仍偏“算法输入/输出页”的问题，参考成熟医院辅助诊断平台规格（`platform_srs_and_design_spec.md`），在不推翻第 1~3 周已验收引擎/调度/NiiVue 底座的前提下，系统性升级架构与需求规格并补齐缺失的软件工程必备文档。
- **提示词要点**：参考医院平台综合规格文档，修改并扩展库内全部相关文档，补全软件开发过程必要文档（ADR、API 契约、UI/UX 规范、测试方案、部署运维、术语表、答辩剧本、README）。
- **产出**：
  - **ADR 体系完整补齐**：新增 `docs/adr/001-dual-queue-async.md`、`003-storage-backend-abstraction.md`、`004-immutable-run-rerun-and-cache.md`、`005-polling-and-pg-single-source.md` 与本次大改核心授权决策 `006-clinical-platform-expansion.md`（保留原已验收 `002-ras-coordinates.md`）；
  - **核心设计升级**：升级 `docs/architecture.md`（v2.5 → **v3.0**，8 张核心表向后兼容扩充至 4 大域 19 张业务表，规划 `0002` / `0003` 增量迁移、临床规则引擎、质控审阅 SoD、病例图文会诊、Word/HTML 双报告与外部 AI 适配契约）与 `docs/srs.md`（v1.1 → **v2.0**，11 大功能域 + 4 角色层级 RBAC + 私有项目白名单隔离）；
  - **补全缺失软件工程文档**：新增 `docs/api-contract.md`、`docs/ui-ux-design-spec.md`、`docs/test-plan.md`、`docs/deployment-and-ops.md`、`docs/domain-glossary.md`、`docs/defense-qa.md` 及根目录 `README.md`；
  - **同步约束红线**：更新 `AGENTS.md` 至 v3.0（固化第 2 周实战发现的 `pipeline_runs → node_executions` 行锁顺序、向后兼容迁移与 4 角色/白名单/SoD 安全红线）。
- **发现的问题**：
  1. 原仓库仅存在 `ADR-002`，蓝图引用的 `ADR-001/003/004/005`、接口契约、UI/UX 规范、测试方案、部署运维、术语表、答辩剧本及根目录 `README.md` 均缺失。
  2. 参考文档原系统基于 Java/MySQL/Vue/WebRTC/6 个独立 AI 服务且存在未鉴权接口与分析结果未持久化缺陷，不能直接照搬异构技术栈。
- **修正**：保留参考文档的成熟医院业务闭环（患者/病历/分类字典/评估规则建议/会诊/统计看板/Word 导出/UI 视觉与全中文文案），原生融合到 MedRecon Studio 现有 FastAPI + PostgreSQL + Celery 双队列 + `medrecon-engine` + React/Tailwind v4/NiiVue 架构中，坚持 PG 单源状态 + 分级轮询与 100% 鉴权，并明确将 WebRTC 与外部 GPU/LLM 服务划入 v2.0 插件演进。
- **测试证据**：文档阶段未改动业务源码，第 1~3 周既有代码与测试基线（`engine` 21 passed、`backend` 20 passed、前端构建通过）零破坏；下一步可直接按 `ADR-006` 与 `docs/architecture.md` v3.0 §7 启动 Week 4a/4b 增量开发。


## 2026-12-21 · v3.1 规划增量：全局浮动聊天窗口、双通道 AI 诊疗建议与 Phase C 扩展页

- **任务**：按用户反馈将「全局浮动在线聊天窗口（会诊群 + 1v1 私聊 + 贴图占位）」与「规则引擎 + 可插拔 LLM API 双通道智能诊疗建议」正式纳入仓库规划，并梳理对标参考系统的左侧导航栏 Phase C 可选成熟度扩展页。
- **提示词要点**：加入全局浮窗聊天与双通道智能诊疗建议；补充提升成熟度的类似业务与左侧导航栏扩展建议。
- **产出**：更新 `docs/architecture.md`、`docs/srs.md`、`docs/api-contract.md`、`docs/ui-ux-design-spec.md` 及交互式前端效果图 `medrecon_v3_ui_mockup.html`（含可点击浮窗聊天抽屉、双通道建议与断网降级演示、5 组侧边栏预览）。
- **发现的问题**：参考系统功能多（16 页面）但包含高显存本地大模型、实验动物模块与无内网 TURN 的 WebRTC；直接照搬会失控。
- **修正**：核心保留低成本高感知的“浮窗群聊+私聊”与“OpenAI 兼容 LLM API + 规则兜底”以及专科评估量表；其余高颜值功能（三维模型资产库、一键快捷重建、报告交付中心、AI 模型插件中心、知识库 RAG、科室公告栏）统一列为 Phase C 可选页渐进开放，不新增任何重型中间件。
- **测试证据**：文档与原型更新阶段，未修改 `engine/`/`backend/`/`frontend/` 业务源码，Week 1–3 基线测试零破坏。
- **v3.1 正式合入补充（2026-12-21）**：经用户确认，将「6 个增强页面（科室公告栏、一键快捷重建台、三维模型资产库、AI 模型插件中心、报告与交付中心、临床知识库 RAG）+ 专科临床评估量表库 + 完整个人中心（含阅片偏好、星标收藏与复用 `audit_logs` 的近期登录记录）+ 帮助与术语中心」正式纳入规划（`0004` 增量迁移与 Phase C 交付）；明确排除绩效 OA、自由自助注册+短信找回、拖拽仪表盘/i18n 与独立网盘。

## 2026-12-21 · v3.1 需求最终封版（Tag: `docs-v3.1-sealed`）

- **任务**：合入最后 7 项成熟平台细节并正式封版，冻结需求边界，准备进入阶段 4a 编码实施。
- **变更内容**：正式纳入① 审阅单转派/移交、② 加急单 SLA 超时预警、③ 聊天 `@提及` 通知与 2 分钟内撤回、④ 导出报告防外泄水印、⑤ 活跃会话“退出所有设备”与管理员强制下线（`users.token_valid_after`）、⑥ CSV 批量导入用户与运维备份状态展示、⑦ 受鉴权内网直达链接/二维码；明确排除全局搜索 `Ctrl+K` 与病例时间线 Timeline。
- **同步文档**：`docs/architecture.md`（v3.1 封版）、`docs/srs.md`（v2.1 封版）、`docs/api-contract.md`、`docs/ui-ux-design-spec.md`、`docs/test-plan.md`、`AGENTS.md`。
- **测试证据**：文档阶段未改动业务源码，第 1~3 周基线零破坏。封版后不再扩充需求，按阶段 4a → 4b → 5a → 5b–6 稳步实施。

## 2026-12-21 · 阶段 4a：v1.0-Core 核心闭环收尾（Tag: `week4a-core-complete`）

- **任务**：严守 `0001_initial_schema.py` 零修改、不新建业务扩表迁移红线，复用现有 8 张核心表补齐 `v1.0-Core` 剩余 7 大交付闭环（PG 单源取消与重跑、产物血缘图、GT 绑定保护与 3D 量化对比评测、阅片截图与同步自包含离线 HTML 报告、单主序列 DICOM PS3.15 脱敏导出、管理员用户管理与全局审计导出台账、NiiVue 剖切面/着色器与数据集 GT 导入脚本）。
- **提示词要点**：按封版基线先核对代码并输出计划确认 → 确认后实施 → 跑通 `engine`/`backend` 全量回归与 `TC-C01~TC-C06`、`gen:api`/`typecheck`/`build`、真实混合环境浏览器 E2E（0 控制台/WebGL 错误），提交并打标 `week4a-core-complete`。
- **产出**：
  - **引擎与脚本（`engine/` + `scripts/`）**：`evaluation/{__init__,metrics}.py`（3D Dice/IoU/体积差、跨网格 `resample_from_to(order=0, cval=0)` 对齐、双网格对比）、`deid/{rules.yaml,dicom_deid.py}`（Zip Slip/Bomb 防护、主 CT 序列提取、PS3.15 脱敏、`file_meta (0002,0003)` 同步与零明文 `deid_report`）、扩展 `deid/{ingest,__init__}.py`、`scripts/make_mock_phi_dicom.py`、更新 `datasets/manifest.yaml` & `scripts/seed_datasets.py`（支持 GT 掩码绑定）、`engine/tests/{test_evaluation,test_dicom_deid}.py` 并扩展 AST 分层卫生检查覆盖 `evaluation/`；
  - **后端（`backend/`）**：`orchestrator.py` 修正 `CANCELLING` 下游 `SKIPPED` 传播；`run_service.py` 新增 `cancel_run`（严格先锁 `pipeline_runs` 再锁 `node_executions`）、`rerun_run`（`parent_run_id` 同快照缓存重跑）与 `get_run_lineage`；`volume_service.py` 开放 `.zip -> DICOM`、暴露 `gt_artifact_id`/`deid_dicom_artifact_id` 并实现 `bind_ground_truth_mask`（包围盒重叠校验 + `409 GT_IN_USE`）；新增 `workers/tasks_eval.py`、`services/{evaluation_service,screenshot_service,report_builder,user_service}.py`、`templates/run_report.html`、`schemas/{evaluation,admin}.py`、`api/v1/{evaluations,users,audit_logs}.py`；`artifacts.py` 与 `audit_service.py` 对齐 `EXPORT_STL` / `EXPORT_REPORT_HTML` / `EXPORT_DICOM_ZIP`；新增 `tests/test_phase4a_integration.py`；
  - **前端（`frontend/`）**：`npm run gen:api` 同步最新 `schema.d.ts`；新增 `Modal`/`ConfirmDialog`、`/evaluations`（双色叠加 + 历史刷新恢复）、`/admin/users`、`/admin/audit`（含 `EXPORT_*` 快捷筛选）；增强 `NiiVueViewer` & `syncViewerLayers`（多标签离散配色 `I:[0..5]`、双掩码/双 STL 叠色、3D 剖切面、网格着色器切换、同帧 `drawScene()` PNG 截图）；增强 `RunDetailPage`（取消二次确认、`CANCELLING` 取消中态、一键重跑、血缘图、截图/离线报告归档）与 `VolumeDetailPage`（GT 上传/叠图与 `deid_report` + 脱敏 Zip 下载）。
- **发现的问题**：
  1. 首次运行引擎单测时，`pydicom` 警示测试脚本生成的 `SOPInstanceUID` 含前导零、`_hmac_anon_id` 生成的 17 位字符超出 VR `SH` 16 位上限；跨网格测试中粗/细网格未按体素中心对齐导致最近邻 Dice 为 `0.824`。
  2. `test_tc_c03` 初次断言了别名字段 `metadata`，而 FastAPI JSON 序列化键名为 `artifact_metadata`。
  3. 重建 Docker Worker 镜像时容器构建网络无法连接外部 PyPI 镜像（`Errno 111 Connection refused`）；经 `docker exec` 核实既有镜像已内置 `pydicom`/`yaml`/`nibabel`/`trimesh`/`celery`（`jinja2` 仅在宿主机 FastAPI 同步渲染报告使用）。
- **修正**：
  1. 去除模拟 `SOPInstanceUID` 前导零，将 `_hmac_anon_id` 缩短至 16 位以内，修正跨网格夹具中心对齐偏移。
  2. 更新 `test_tc_c03` 断言为 `artifact_metadata`。
  3. 在 `deploy/docker-compose.dev.yml` 为 `worker_default` / `worker_compute` 增加只读源码挂载与 `PYTHONPATH: /app/engine:/app/backend` 免重建热加载，重启宿主机 uvicorn 并重新执行 `npm run gen:api`。
- **测试证据**：
  - `pytest engine/tests -v`：`27 passed, 55 warnings`（含原 21 项 + 3D 评测 + DICOM 脱敏零明文 PHI + Zip Slip/Bomb + AST 卫生检查）。
  - `pytest backend/tests -v`：`26 passed`（含原 20 项 + `TC-C01`~`TC-C06` 全绿）。
  - `frontend`：`npm run gen:api && npm run typecheck && npm run build` 退出码 `0`。
  - `git diff backend/alembic/versions/0001_initial_schema.py` 为空，未新增任何迁移脚本。
  - 真实混合环境（Host FastAPI `:8000` + Vite `:5173` + Docker PG/Redis/双 Worker）浏览器 7 步端到端验收全部 PASS（`0` 控制台错误、`0` WebGL 错误）：
    1. 上传 `mock_phi_ct.zip` 入库 `CT-F29D4D64-80A3`（`READY`），`deid_report` 显示主序列 `16` 层、忽略 `1` 个辅助序列、日期偏移 `-117` 天、清除私有标签 `32` 个、重映射 UID `19` 个，页面零明文 PHI，下载 `dicom_deid.zip` 成功；
    2. 绑定 `mock_gt.nii.gz`（`5.63 cm³`，`704` 体素）并在 NiiVue 正常叠加；
    3. 骨骼重建 `Run 1f955f12` 完成后点击「一键重跑」生成 `Run 70235e84`（`重跑自：1f955f12`，`缓存命中 9/9`），血缘图正确显示 `raw` 源与跨 Run 缓存根来源；
    4. 3D 模式剖切面、着色器切换（`Outline → Phong`）、截图存档（`97.1 KB`）与离线 HTML 报告生成（`report_4362aa95.html`，`147,365 B`，含 `data:image/png;base64,` 内联图、全内联 `<style>`、零外链 URL、防外泄水印与免责声明）均验证通过；
    5. `/evaluations` 对比 GT vs `bone_clean.mask`（`3D Dice: 0.8571`、`IoU: 0.7500`、`5.632 vs 4.224 cm³`），刷新页面历史可恢复并渲染双色叠图；回病例详情尝试替换已引用 GT 返回 `409 GT_IN_USE`；
    6. `/admin/users` 新建并二次确认停用 `e2e_temp_rev`；`/admin/audit` 筛选 `EXPORT_*` 可见 `EXPORT_DICOM_ZIP`、`EXPORT_REPORT_HTML`、`EXPORT_STL`；`reviewer` 登录隐藏管理菜单，直访 `/admin/users` 正确渲染 `403 · 无权访问` 卡片。

## 2026-12-22 · 阶段 4b：临床平台大改 Phase A（Tag: `week4b-clinical-phase-a`）

- **任务**：在严格不修改 `0001_initial_schema.py`、不创建 `0003` 迁移、不改动 `engine/medrecon_engine/`、确保 Week 1–4a 全量测试零修改持续全绿的前提下，落地 `0002` 向后兼容增量迁移、4 角色层级 RBAC（增 `CLINICIAN`）与私有项目白名单守卫、Redis 登录防爆破限流、脱敏患者/分类字典/临床申请单与规则引擎参考建议持久化、角色化临床工作台 2×2 ECharts 看板以及常驻左侧分组导航 + 顶栏项目切换重构。
- **提示词要点**：按已确认的阶段 4b 计划推进 → 完成自动化与混合环境浏览器 E2E 验收 → 修复发现问题 → 追加日志并提交打标 `week4b-clinical-phase-a`。
- **产出**：
  - **迁移与 ORM（`backend/`）**：新增 `alembic/versions/0002_clinical_archive_and_projects.py`（修订号 `0002_clinical_archive`，新建 `projects` / `project_members` / `patients` / `clinical_categories` / `clinical_records` 5 表，幂等初始化 `default (SHARED)` 项目、回填历史 `volumes` 与 5 类临床分类；为 `users` / `volumes` / `pipeline_templates` 增可空/默认扩展列）；新增 `app/models/clinical.py`，更新 `models/{user,volume,pipeline,__init__}.py`。
  - **安全与业务服务**：新增 `app/core/rate_limit.py`（Redis `login_ratelimit:{ip}:{username}`，5 次/300 s 返 `429`）、`security.py` 增加 `token_valid_after` 校验、`auth_service.py` 接入限流；新增 `services/{project,patient,category,clinical_rule_engine,clinical_record,dashboard}_service.py`、`schemas/clinical.py`、`api/v1/{projects,patients,clinical_categories,clinical_records,dashboard}.py` 并注册至 `router.py`；为 `volumes`/`runs`/`artifacts`/`evaluations` 全部接入 `ensure_project_access`（私有非成员先提交 `PROJECT_ACCESS_DENIED` 审计再返 `403`）与 `?project_id=` 筛选，限制 `DICOM_ZIP` 仅 `ADMIN`/`RESEARCHER` 下载；`templates` 新增元数据 `PATCH /templates/{id}`；更新 `scripts/seed_users.py` 增第 4 角色 `clinician`（`CLINICIAN`）并补全中文显示名与科室；新增 `backend/tests/test_phase4b_clinical_platform.py`。
  - **前端（`frontend/`）**：安装 `echarts`，通过 `npm run gen:api` 重新生成 `schema.d.ts` 并更新 `api/client.ts`；新增 `features/projects/ProjectContext.tsx`、`components/layout/SidebarLayout.tsx`（56px 顶栏 + 项目切换下拉 + 通知铃铛占位 + 228px/64px 左侧分组导航）、`components/charts/EChartCard.tsx`（`ResizeObserver` + 卸载强制 `chart.dispose()`）、`pages/{DashboardPage,PatientsPage,ClinicalRecordsPage,ClinicalRecordDetailPage,AdminProjectsPage,AdminCategoriesPage}.tsx`；更新 `App.tsx`（`/` → `/dashboard`、中文 404 兜底）、`LoginPage.tsx`、`ProtectedRoute.tsx`、`VolumesPage.tsx`、`RunsPage.tsx`、`EvaluationsPage.tsx`、`AdminUsersPage.tsx` 与 `Modal.tsx`（补可选 `description` 属性）。
- **发现的问题**：
  1. 首次运行 `alembic upgrade head` 报错 `StringDataRightTruncation`：Alembic 默认 `alembic_version.version_num` 为 `VARCHAR(32)`，而修订号 `"0002_clinical_archive_and_projects"` 为 34 字符。
  2. 初次 `tsc --noEmit` 报错 `Modal` 缺少可选 `description` 属性、`DashboardPage` OpenAPI 可选数组空值保护与 `PatientsPage` 未使用 `React` 导入。
  3. 浏览器 E2E 实测（较窄视口下 `final_step_49.png`）发现顶栏项目切换器因 `hidden md:flex` 在 `< 768px` 时隐藏。
- **修正**：
  1. 将 `0002` 迁移修订号缩短为 `"0002_clinical_archive"`（保持文件名不变）并重新迁移成功。
  2. 为 `Modal.tsx` 补齐可选 `description` 属性，在 `DashboardPage.tsx` 补 `?? []` 并移除未使用导入。
  3. 将 `SidebarLayout.tsx` 顶栏项目切换器改为全视口可见（`flex`，小屏 `max-w-[160px]`、桌面 `md:max-w-[230px]`），重新构建并通过浏览器复验。
- **测试证据**：
  - `git diff backend/alembic/versions/0001_initial_schema.py`：为空（零修改）；未创建 `0003` 迁移。
  - `alembic upgrade head` & `seed_users.py`：dev 库升级至 `0002_clinical_archive`，`created=1 (clinician), updated=3`。
  - `pytest engine/tests -v`：`27 passed, 55 warnings`（零改动）。
  - `pytest backend/tests -v`：`31 passed, 53 warnings`（原 26 项零修改全绿 + 新增 `TC-B01`/`TC-B02`/`TC-B03`/`TC-B06`/`TC-B08` 5 项全绿）。
  - `frontend`：`npm run gen:api && npm run typecheck && npm run build` 退出码 `0`。
  - 真实混合环境浏览器 E2E（`http://127.0.0.1:5173`，`admin` → `clinician` → `researcher` 全部流程，`0` 控制台错误、`0` WebGL 错误）：
    1. `admin` 登录直达 `/dashboard`（4 KPI + 2×2 ECharts `7/14/30` 天切换 + 侧栏折叠/展开）；`/admin/projects` 新建 `PRIVATE` 项目 `cardio_priv` 并仅加 `researcher`；`/admin/categories` 验证 5 预置分类并新建/启停 `pelvis_e2e`；`/admin/users` 显示 `clinician`（`张临床医师` · `临床医师`）。
    2. `clinician` 登录确认侧栏隐藏「重建工坊」与「系统治理」、直访 `/workbench` 呈现 `403 · 无权访问`、项目列表不含 `cardio_priv`；`/patients` 输入手机号被 `400 PHI_INPUT_REJECTED` 拦截后建档 `PAT-E2E-001`；`/clinical-records` 发起加急申请单 `CR-20261221-92B0`。
    3. `researcher` 登录工作台待办置顶看到加急 `CR-20261221-92B0`，顶栏项目切换器实时可见并验证切换 `胸外私有课题` 时 `授权病例总数` 从 `2 → 0 → 2` 联动更新；进入一体化诊疗页绑定 `CT-F29D4D64-80A3` 与 `Run 70235e84`，NiiVue 2D/3D 叠图正常；切换「创伤急救 Ⅰ~Ⅴ 级」勾选「张力性气胸」保存生成规则参考建议（`Ⅰ级 · 濒危/即刻致命伤（单项否决）`、`DISABLED`、强制免责声明），刷新页面后模型与参考建议均完整持久化。

## 2026-12-23 · 定位 A 收束：重构质控预检引擎与清理场景-能力错位

- **任务**：用户确认系统采用 **定位 A（影像后处理 / 医工科研团队的可复现三维重建与质控工作台）**，排查全仓类似 `clinical_rule_engine.py`（创伤急救抢救量表）的场景与工具能力错位问题，梳理并修改代码、测试与全套工程文档。
- **提示词要点**：确认定位 A → 梳理文档调整清单与 `clinical_rule_engine.py` 改造方案 → 找出并修改全仓同类错位问题。
- **产出**：
  - **后端规则引擎与业务口径（零迁移、零改 `engine/`）**：重构 `backend/app/services/clinical_rule_engine.py` 为 **`recon_qc_precheck`（交付质控预检：`PASS/WARN/BLOCK`）+ `benchmark_protocol`（科研复现预检：`READY/PARTIAL/INCOMPLETE`）**（兼容旧 `trauma_triage` / `thoracic_bone_preop` 记录并自动规范提示）；更新 `schemas/clinical.py`、`services/clinical_record_service.py`（传入 `evaluation_count` 与确定性排序 `node_executions`）、`services/category_service.py`、`services/report_builder.py`、`models/clinical.py` 注释、`scripts/seed_users.py` 及 `backend/tests/test_phase4b_clinical_platform.py`。
  - **前端页面与布局**：重构 `ClinicalRecordDetailPage.tsx` 为重建交付与质控核验台（双预检模式，移除急救生命体征/LLM 占位）；更新 `PatientsPage.tsx`（「脱敏受试者 / 档案状态：处理中/已完成/已归档」，保留旧 `DISCHARGED` 枚举零迁移）、`ClinicalRecordsPage.tsx`、`DashboardPage.tsx`、`LoginPage.tsx`（顺带修复移动端 `v1.0-Core` 版本残留）、`SidebarLayout.tsx`、`ProtectedRoute.tsx`、`AdminUsersPage.tsx`、`AdminCategoriesPage.tsx`。
  - **文档与口径一致性修复**：更新 `README.md`、`docs/srs.md`（v2.2）、`docs/architecture.md`（v3.2）、`docs/api-contract.md`、`docs/ui-ux-design-spec.md`、`docs/test-plan.md`、`docs/deployment-and-ops.md`（修复 `STORAGE_ROOT` 路径错位并标注生产 Compose/Nginx 待落地）、`docs/defense-qa.md`（补定位 A 取舍反思 Q2、代码行数口径、两组缓存实测场景、`StorageBackend` 真实边界）及 `docs/adr/006` 定位 A 收束补充。
- **发现的问题**：
  1. 原 `clinical_rule_engine.py` 含 `trauma_triage`（张力性气胸 → 建立双通路静脉补液/抢救通道），与离线 3D 重建工具能力严重错位；
  2. `patients` 展示「已出院」、分类描述含「椎弓根置钉/内固定创伤评估」、多处页面与文档残留「辅助诊疗/病历/医院 OA/浮窗私聊/`pgvector` RAG/外部 LLM 方案」等超范围或错位表述；
  3. 同步检出文档与代码漂移：`README` 版本/表数（19 vs 24 vs 实际 13）、`STORAGE_ROOT` 路径不一致、`LoginPage` 移动端 `v1.0-Core` 残留。
- **修正**：保持全部数据库表结构、枚举字面量（`CLINICIAN`、`DISCHARGED`）与 `engine/` 内核零破坏；将前后端可见文案、预检规则、测试与文档全部收束至定位 A，诚实区分已落地与 Phase B / v2.0 边界。
- **测试证据**：
  - 离线规则引擎与 Schema 断言脚本：覆盖 `recon_qc_precheck`（`PASS`/`BLOCK`、非水密/层厚/各向异性/体积偏差/面数上限）、`benchmark_protocol`（`READY`/`PARTIAL`/`INCOMPLETE`）、旧 `trauma_triage` 记录自动规范无抢救文案、`GeneratePlanRequest` 拒绝 `trauma_triage` 与预置分类描述校验，全部通过。
  - `openapi-typescript`（离线导出 `app.openapi()` → `frontend/src/api/schema.d.ts`）+ `npm run typecheck` + `npm run build`：退出码 `0`（生成 `dist/assets/index-Ct54uBM0.js`、`index-D_U_u-as.css`）。
  - `pytest backend/tests -v`（启动 Docker PG/Redis 后实测）：首次捕获 `clinical_record_service.py` 中 `node_executions` 使用 `finished_at.asc().nulls_last()` 导致 `finished_at=None` 的旧节点覆盖最新节点，已修正为 `nulls_first()`；另 `test_phase4a_integration.py::test_tc_c05` 旧免责声明断言同步更新为「不构成医疗器械诊断或临床治疗决策」。复跑后 `30 passed` + `test_tc_c05` 单测 `1 passed`（合计 **31/31 全绿**）。
  - 启动混合环境（FastAPI `:8000` + Vite `:5173`）委托浏览器子代理进行全页面巡检预览。
  - `git diff` 核查：未改动 `0001_initial_schema.py`、`0002_clinical_archive_and_projects.py` 及 `engine/medrecon_engine/`。


## 2026-12-23 · 文档口径对齐与一致性修复

- **任务**：修复阶段 4b 复核发现的 4 处文档自相矛盾与口径不统一问题（纯 Markdown 对齐，零改动业务源码与数据库迁移）。
- **产出**：
  - [README.md](README.md) 与 [docs/architecture.md](docs/architecture.md)：统一版本号为 `v3.1` / `SRS v2.1`，明确区分“当前 4b 已落地 `0001`+`0002` 共 13 张表”、“阶段 5a `0003` 累计 19 张表”与“Phase C `0004` 终态 24 张表”，修正 §5.1 迁移批次标签。
  - [docs/adr/004-immutable-run-rerun-and-cache.md](docs/adr/004-immutable-run-rerun-and-cache.md) 与 [docs/defense-qa.md](docs/defense-qa.md) Q7：明确区分两轮真实缓存复用实测参数口径——第 2 周 Docker API 实测（`smooth_1.iterations` `10 → 15`，`56.70 s → 7.27 s`）与第 3 周前端改参实测（`10 → 18`，`56.70 s → 8.20 s`）。
  - [docs/defense-qa.md](docs/defense-qa.md) Q1 & 第二节：补充截至阶段 4b 的非生成源码行数口径（`engine` 2,478 行 `11.9%`、`backend/app` 8,063 行 `38.7%`、`frontend/src` TS/TSX 10,309 行 `49.4%`，业务与平台层合计 `88.1%`）；为 5 分钟答辩剧本增加 `v1.0-Full` 最终态标注及“4b 当前可演示 vs 5a/5b–6 待解锁”清单。
- **测试证据**：纯文档修正，未改动任何 `engine/`、`backend/`、`frontend/` 源码与迁移脚本，阶段 4b 全量测试基线零影响。


## 2026-12-23 · 阶段 5a（精简版 Phase B）：可复现三维重建与质控闭环（Tag: `week5a-qc-loop`）

- **任务**：在严格不修改 `0001_initial_schema.py`、`0002_clinical_archive_and_projects.py` 及 `engine/medrecon_engine/` 的前提下，按 WP-0 → WP-1 → WP-2 → WP-3 → WP-4 → WP-5（含 B 回收站与 C 运维看板/动态参数字典，暂不含 A 讨论流与 D `.docx`/CSV 及全部 v2.0 移出项）落地可复现三维重建与双门禁质控闭环。
- **提示词要点**：先核对基线与既有测试影响并获得确认（允许仅将 `test_phase4a_integration.py::test_tc_c04` 中 DICOM 入库状态断言调整为 `PENDING_DEID_REVIEW`）→ 按 WP-0~WP-5 顺序编码 → 跑通全量测试、`gen:api`/`typecheck`/`build` 与混合环境浏览器 E2E → 更新日志、提交并打标 `week5a-qc-loop`。
- **产出**：
  - **WP-0 修复**：`clinical_record_service.py`（先完成全部 `ensure_project_access` 与字段校验再改写 ORM，限制 `PATCH` 随意修改 `status`，禁止经 `PATCH` 直接置 `APPROVED` 及 `CLINICIAN` 置 `IN_REVIEW/APPROVED/DELIVERED`）；`project_service.py`（`ensure_project_access` 拒绝时改用独立短事务记录 `PROJECT_ACCESS_DENIED`，不误提交调用方事务）；`rate_limit.py`（改用共享 `ConnectionPool` 并 `try/finally: client.close()` 防止连接泄漏）；`celery_app.py`（`task_soft_time_limit=630`、`task_time_limit=720`）、`orchestrator.py`（`TIMEOUT_GRACE_SECONDS=120`）、`db.py`（`pool_size=10, max_overflow=20`）。
  - **WP-1 迁移与 ORM**：新增 `backend/alembic/versions/0003_qc_collab_and_governance.py`（revision `"0003_qc_collab_governance"`，25 字符），建 6 张表（`batches`、`review_tasks`、`review_comments`、`consultation_messages`〔仅 `RECORD|PROJECT` 精简列〕、`notifications`、`system_settings` 并幂等预置 `urgent_sla_hours: 4` / `report_org_title` / `default_window_presets`），为 `pipeline_runs` 增可空 `batch_id` 与默认 `'NONE'` 的 `review_status`；新增 `app/models/governance.py` 并更新 `models/{pipeline,__init__}.py`。
  - **WP-2 双门禁**：门禁一（`tasks_ingest.py` DICOM 入库置 `PENDING_DEID_REVIEW` 并推通知，NRRD/NIfTI 保持直达 `READY`；`volume_service.py` & `api/v1/volumes.py` 新增 `approve-deid`/`reject-deid`；`run_service.create_run` 拦截未放行 DICOM 返回 `409 DEID_REVIEW_REQUIRED`；前端 `VolumeDetailPage.tsx` 与 `VolumesPage.tsx` 补脱敏复核放行/拒绝 UI）；门禁二（新增 `review_service.py`、`api/v1/reviews.py`，实现提审、RAS 坐标批注、转派、打回必填原因与 SoD `409 SOD_VIOLATION` 拦截；前端新增 `ReviewPanel.tsx`、`ReviewsPage.tsx`，扩展 `NiiVueViewer.tsx` 十字线 RAS 坐标回调并接入 `RunDetailPage.tsx` 与 `ClinicalRecordDetailPage.tsx`）。
  - **WP-3 报告 ViewModel、跑批与通知**：重构 `report_builder.py` 抽出 `build_report_context` 并扩展 `run_report.html` 并入 `report_org_title`、关联委托单离线质控预检结果（`reference_plan`）与最新门禁二签核结论/批注摘要；新增 `batch_service.py`、`api/v1/batches.py` 及前端 `/batches`、`/batches/:id`；新增 `notification_service.py`、`api/v1/notifications.py`，在入库/放行/拒绝/运行终态/提审/转派/打回/签收节点推送通知，接入 `SidebarLayout.tsx` 顶栏铃铛（30 s 轮询，切后台暂停）。
  - **WP-4 账户安全与帮助**：`security.py` 升级高精度 `iat` 与 `token_valid_after` 实时吊销；新增 `POST /auth/change-password`、`POST /auth/logout-all`、`POST /users/{id}/reset-password`、`POST /users/{id}/force-logout`；前端顶栏接入 `AccountSecurityModal.tsx`（不建 `/profile`），侧栏底部新增纯静态离线 `/help`（`HelpPage.tsx`），`AdminUsersPage.tsx` 补重置密码与强制下线。
  - **WP-5 精简治理（B + C）**：新增 `recycle_bin_service.py`、`api/v1/recycle_bin.py` 与 `/recycle-bin`；新增 `setting_service.py`、`ops_service.py`、`api/v1/{settings,ops}.py` 与 `/admin/ops`（只读健康/队列/存储/24h 失败任务，零连接串/密钥暴露、零新增 Redis 业务状态键），`clinical_record_service.py` 与 `dashboard_service.py` 动态读取 `system_settings["urgent_sla_hours"]`。
- **既有测试变更说明（1 行）**：经用户明确确认，仅将 `backend/tests/test_phase4a_integration.py::test_tc_c04_dicom_deid_zip_upload_and_export_audit` 中 `assert detail["status"] == "READY"` 调整为 `assert detail["status"] == "PENDING_DEID_REVIEW"`，以匹配 WP-2 门禁一 DICOM 脱敏复核放行规则（复核态下 `ADMIN`/`RESEARCHER` 仍可正常下载 `dicom_deid.zip` 核验并记 `EXPORT_DICOM_ZIP` 审计）；其余 30 项旧测试零修改持续全绿。
- **发现的问题**：
  1. 初次编写 `test_phase5a_qc_batch_notify.py` 辅助函数时，在 `storage.put_file_atomic` 移动临时文件后才读取 `st_size` 且 `Volume`/`Artifact` 间缺少 `db.flush()`。
  2. 浏览器 E2E 实测捕获真实后端 500 缺陷：`dashboard_service.py` 为技师/审阅员新增了 `kind="volume_deid"` 与 `kind="review_task"` 待办项，但 `DashboardTodoItem.kind` 的 Pydantic `Literal` 仅允许 `'clinical_record' | 'volume' | 'run'`，导致 `reviewer` 落地 `/dashboard` 时触发 `ValidationError`。
- **修正**：
  1. 修正测试夹具 `st_size` 读取顺序并补充 `db.flush()`。
  2. 将 `schemas/clinical.py::DashboardTodoItem.kind` 扩展为 `Literal["clinical_record", "volume", "run", "volume_deid", "review_task"]`，同步补全 `DashboardPage.tsx` 中文状态标签，并在 `test_phase5a_qc_batch_notify.py` 增补技师/审阅员看板待办回归断言后重启后端与浏览器复验通过。
- **测试证据**：
  - 红线校验：`git diff backend/alembic/versions/0001_initial_schema.py backend/alembic/versions/0002_clinical_archive_and_projects.py engine/medrecon_engine/` 均为空。
  - `alembic upgrade head`：dev 库顺利升级至 `0003_qc_collab_governance (head)`（累计 19 张表）。
  - `pytest engine/tests -v`：**27 passed**（零改动）。
  - `pytest backend/tests -v`：**36 passed**（原 31 项 + 新增 `test_phase5a_qc_batch_notify.py` 5 项全绿，覆盖 `FIX-1~4`、`TC-B04`、`TC-B05`、`TC-B07`、`TC-B09`、通知、改密/退出所有设备/重置密码/强制下线、回收站、动态 SLA 与 `/ops/overview`）。
  - `frontend`：`npm run gen:api && npm run typecheck && npm run build` 退出码 `0`（生成 `dist/assets/index-DpXum7jF.css`、`index-D4LnHhnX.js`）。
  - 混合环境浏览器 E2E（`http://127.0.0.1:5173`，`1440×900`，`0` 控制台/WebGL 错误、`0` 异常 4xx/5xx）：
    1. `clinician` 建脱敏受试者 `PAT-P5A-E2E` 与加急委托 `CR-20261223-8CAF`，验证 `/help` 与顶栏 `AccountSecurityModal`；
    2. `researcher` 上传 `mock_phi_phase5a.zip` 入库 `CT-67C9D92B-C0A5`（`PENDING_DEID_REVIEW`）并经门禁一放行至 `READY`；创建批量作业 `27f6203a`（2/2 成功，50% 缓存命中）；绑定委托并执行质控预检（`WARN`）后提交第 1 轮审阅，自审点击「签收定稿」被后端 `409 SOD_VIOLATION` 准确拦截；
    3. `reviewer` 从顶栏通知铃铛直达委托核验台，在 NiiVue 切片画布拾取十字线坐标 `RAS (21.21, -24.20, -3.00) mm` 登记缺陷批注并打回返工；
    4. `researcher` 收到打回通知后对 Run `691a25a7` 执行「一键重跑」生成 Run `0fecf4b1`（9/9 节点 `缓存命中 · 0 ms`），提交第 2 轮审阅并巡检 `/recycle-bin`；
    5. `reviewer` 签收定稿第 2 轮并生成离线 HTML 报告 `report_db749e12.html`（实盘核验包含 9/9 `缓存 0 ms`、`CR-20261223-8CAF` 预检结论与第 2 轮「已签收定稿」签核栏）；修复后复验 `reviewer` 访问 `/dashboard` 与 `/reviews` 均 HTTP 200 零异常。


## 2026-12-23 · 阶段 5a 补齐可选 A（质控讨论流）与 D（Word `.docx` 报告 + CSV 汇总导出）

- **任务**：在进入 5b 生产容器化交付前，基于已落地的 `consultation_messages` 表与 `build_report_context` ViewModel（零新增数据库迁移、零改动 `0001`/`0002`/`0003` 与 `engine/medrecon_engine/`），补齐定位 A 精简版质控协同讨论流（A）以及 Word `.docx` 报告与 3D 量化对比 CSV 汇总导出（D）。
- **提示词要点**：先补齐可选 A 与 D，再进入生产交付。
- **产出**：
  - **A（质控协同讨论流）**：新增 `backend/app/services/consultation_service.py` 与 `backend/app/api/v1/consultations.py`（`GET/POST /api/v1/consultations/messages`，仅 `scope_type: RECORD | PROJECT`，支持 `after_id` 增量拉取、强制项目白名单守卫、反明文 PHI 正则校验与 `CONSULT` 站内通知，不含全站私聊/群聊/`@提及`/2 分钟撤回/语音条）；前端新增 `frontend/src/features/consultation/ConsultationPanel.tsx`（3 s 轮询、切后台暂停、支持引用已存档截图）并挂载至 `ClinicalRecordDetailPage.tsx`。
  - **D（Word `.docx` 报告 + 对比 CSV）**：安装并声明 `python-docx>=1.1`；在 `report_builder.py` 复用 `build_report_context` 新增 `generate_run_docx_report`（含防外泄页眉页脚、脱敏/几何/DAG/对比/质控预检/门禁二签核与 RAS 批注表、内嵌 PNG 截图与合规免责声明），扩展 `POST /api/v1/runs/{id}/report?format=html|docx`、`EXPORT_REPORT_DOCX` 审计及 `.docx` 响应头；在 `evaluation_service.py` 与 `api/v1/evaluations.py` 新增 `GET /api/v1/evaluations/export.csv`（UTF-8 BOM、项目白名单守卫与 `EXPORT_EVALUATIONS_CSV` 审计）；前端更新 `RunDetailPage.tsx`（新增「导出 Word 报告 (.docx)」按钮与 `REPORT_DOCX` 归档条目）与 `EvaluationsPage.tsx`（新增「导出 CSV 汇总」按钮）。
  - **测试**：在 `backend/tests/test_phase5a_qc_batch_notify.py` 增补 `test_phase5a_opt_a_consultation_and_opt_d_docx_and_csv`，覆盖反 PHI 拦截、增量 `after_id`、私有项目 `403` 隔离、`.docx` 实解析（含签核结论、RAS 坐标、内嵌截图与 `EXPORT_REPORT_DOCX` 审计）及 UTF-8 BOM CSV 导出（含 Dice 指标与 `EXPORT_EVALUATIONS_CSV` 审计）。
- **发现的问题**：无新增阻塞缺陷。
- **修正**：无。
- **测试证据**：
  - 红线校验：`0001`、`0002`、`0003` 迁移与 `engine/medrecon_engine/` 零修改。
  - `pytest engine/tests -v`：**27 passed**。
  - `pytest backend/tests -v`：**37 passed**（全量回归 + 新增 A/D 集成测试全绿）。
  - `frontend`：OpenAPI 类型同步至 `schema.d.ts`；`npm run typecheck && npm run build` 退出码 `0`（生成 `dist/assets/index-CB9tG5Fd.css`、`index-BqJIj6O2.js`）。
  - 混合环境浏览器 E2E（`http://127.0.0.1:5173`，`reviewer`，`0` 控制台/WebGL/异常 4xx·5xx 错误）：
    1. `CR-20261223-8CAF` 右侧「质控协同讨论流」`GET` 200、`POST` 201，消息即时显示并标注「王质控主任 · 质控审阅员」；
    2. Run `0fecf4b1` 点击「导出 Word 报告 (.docx)」：`POST ?format=docx` 201、`GET /artifacts/91e8308c/file` 200（`40,394 B`），归档栏展示 `Word 质控报告 (91e8308c)`；
    3. `/evaluations` 点击「导出 CSV 汇总」：`GET /evaluations/export.csv` 200（`text/csv; charset=utf-8`）。


## 2026-12-23 · 阶段 5b–6：生产容器编排、GitHub Actions CI、Dashboard SQL 下沉与 `coronacases_001` GT 基准（`v1.0-release`）

- **任务**：按经确认的阶段 5b–6 实施计划，完成生产 Docker Compose + Nginx 编排、GitHub Actions CI 流水线、`dashboard_service.py` SQL 聚合下沉优化、`coronacases_001` 真实 CT GT 量化基准、生产全栈扩容/故障隔离/浏览器 E2E 验收以及全套文档定稿与 `v1.0-release` 打标。
- **提示词要点**：Nginx 宿主机端口采用 `${MEDRECON_HTTP_PORT:-8080}:80`；允许经本机代理/镜像拉取 `coronacases_001` 真实 CT 与 GT 掩码；严禁修改 `engine/medrecon_engine/` 与 `0001`–`0003` 迁移。
- **产出**：
  - **WP-1 生产容器编排与 Nginx**：新增 `.dockerignore`、`deploy/Dockerfile.frontend`（`node:20-alpine` → `nginx:1.27-alpine` 多阶段构建）、`deploy/nginx/default.conf`（`client_max_body_size 512m`、`proxy_request_buffering off`、`/api/` 反代 + 客户端 IP 透传 + SPA 回退 + 安全响应头）、`deploy/docker-compose.yml`（`postgres`、`redis` 仅内网；一次性 `migrate` 幂等迁移与种子；`api` + `worker_default` + 可扩容 `worker_compute` + `nginx` `${MEDRECON_HTTP_PORT:-8080}:80`；共享镜像减少 50% 重复构建）；微调 `deploy/Dockerfile.backend`（拷贝 `scripts/`、预建 `/data` 归属 `appuser`、`PYTHONPATH`）与 `deploy/Dockerfile.worker` 及 `.env.example`。
  - **WP-2 GitHub Actions CI**：新增 `.github/workflows/ci.yml`，含 `engine-tests`、`backend-tests`（PG 16 + Redis 7 + `alembic upgrade head`）、`frontend-build` 与 `compose-validate` 4 个并行 Job。
  - **WP-3 Dashboard SQL 聚合下沉**：重构 `backend/app/services/dashboard_service.py`，将 `get_dashboard_summary` 与 `get_dashboard_analytics` 全部下沉至 PostgreSQL `GROUP BY` / `FILTER` / `date_trunc` / `JSONB` 聚合与 `LIMIT` Top-N 查询，同时修复待办超 5 条时 `pending_tasks_count` 截断问题；新增 `backend/tests/test_phase5b_dashboard_sql.py` 覆盖多角色、私有项目隔离、时间窗裁剪、算子缓存省时与 `O(1)` SQL 语句数断言（≤ 10 条）。
  - **WP-4 `coronacases_001` GT 量化基准**：新增可复现评测脚本 `scripts/run_gt_benchmark.py`（零改动 `engine/medrecon_engine/`）；获取公开数据集 `coronacases_001.nii.gz`（88.89 MiB）与 `coronacases_001_lung_mask.nii.gz`（1.27 MiB，`Lung_and_Infection_Mask`），将真实 `sha256`/`gt_sha256` 固化至 `datasets/manifest.yaml` 并产出量化报告 `data/benchmarks/coronacases_001/coronacases_001_benchmark.json`。
  - **WP-5 文档定稿**：同步更新 `docs/deployment-and-ops.md`、`docs/test-plan.md`、`docs/defense-qa.md` 与本日志。
- **发现的问题**：
  1. 本机系统代理 `127.0.0.1:7897` 对海外节点 TLS 握手超时，且开启 Fake-IP 导致 Docker 构建容器内 DNS 将清华 PyPI/npmmirror 解析至 `127.128.0.200` 引发 `Connection refused`。
  2. Docker Hub 及部分海外重定向镜像源（DaoCloud R2 / 1ms.run CloudFront）受代理分流影响拉取 EOF。
- **修正**：
  1. 数据集下载使用 `httpx.Client(trust_env=False)` 直连 `hf-mirror.com` 25 秒稳定拉完并经字节数与 SHA-256 核验；
  2. 基础镜像 `nginx:1.27-alpine` 与 `node:20-alpine` 经华为云 SWR 国内镜像源拉取并打标准官方标签（不污染 Dockerfile）；
  3. 经公共 DNS `223.5.5.5` 解析清华 PyPI 与 npmmirror 真实 IPv4，构建时通过 `--add-host` 绕过 Fake-IP 顺利编完 3 个生产镜像，并将排障方案写入 `docs/deployment-and-ops.md`。
- **测试证据**：
  - 红线校验：`git diff engine/ backend/alembic/versions/` 为空（零修改）。
  - `pytest engine/tests -v`：**27 passed**。
  - `pytest backend/tests -v`：**39 passed**（原 37 项 + 新增 `test_phase5b_dashboard_sql.py` 2 项全绿）。
  - `frontend`：`npm run typecheck && npm run build` 退出码 `0`（Docker 内多阶段构建亦退出码 `0`）。
  - **`coronacases_001` 真实 CT 基准（`512×512×301`，`0.8105×0.8105×1.0 mm`，`ct_lung_recon` 预设）**：离线总耗时 **`51.78 s`**，双肺全前景 **3D Dice = `0.9629`**、**3D IoU = `0.9285`**、体积 GT `3319.69 cm³` vs Pred `3462.00 cm³`（`+142.31 cm³` / `+4.29%`），网格 `1,015,756 → 300,000` 面，表面积 `2541.28 cm²`。
  - **生产 Docker Compose 扩容与故障隔离演练**：`docker compose -f deploy/docker-compose.yml config -q` 退出码 `0`；冷启动 22 s 自动完成 `0001→0003` 迁移与 4 角色/2 预设种子；`--scale worker_compute=2` 正常拉起双计算节点；`stop worker_compute` 期间 `http://127.0.0.1:8080/api/v1/healthz` 仍返 `200 {"status":"ok","checks":{"postgres":"ok","redis":"ok","storage":"ok"}}`；`start worker_compute` 即刻恢复。
  - **生产 Nginx 入口（`http://127.0.0.1:8080`）浏览器 E2E（`0` 控制台错误、`0` WebGL 错误、`0` 异常 4xx·5xx）**：完整走通 `admin`（`/dashboard` + `/admin/ops` 全绿）→ `clinician`（`PAT-PROD-001` + 加急委托 `CR-20261223-5623`）→ `researcher`（上传 `mock_phi_prod_e2e.zip` 门禁一放行 + `ct_bone_recon` 重建 `9/9` + 截图存档 + 离线 HTML & Word `.docx` `155,896 B` 导出 + 质控预检 + 门禁二提审）→ `reviewer`（RAS 坐标批注 `10.50, -5.00, 12.00` + 签收定稿 + 讨论流留痕 + `/batches`/`/evaluations`/`/help` 巡检）。


## 2026-12-24 · 全仓文档口径同步至 `v1.0-release`

- **任务**：对齐 `v1.0-release`（`3d75098`）交付实态，消除多份核心文档中仍停留在 4b/5a 前的版本号、表数/页数、实施状态与源码规模漂移（纯 Markdown 修订，零改动业务源码与迁移脚本）。
- **产出**：
  - [README.md](README.md)：更新至 `v1.0-release`（19 张业务表 / 21 个前端页面 / 22 个 API 模块，`engine` 27/27、`backend` 39/39，`coronacases_001` Dice `0.9629` / `51.78 s`）与生产 Compose 启动入口；
  - [docs/architecture.md](architecture.md)（v3.3）：更新 `0003` 已落地状态、Dashboard SQL 下沉、v2.0 未建表边界与 Week 5a / 5b–6 里程碑状态；
  - [docs/srs.md](srs.md)（v2.3）：将 `FR-1.3`、`FR-1.5` 更新为已落地；
  - [docs/api-contract.md](api-contract.md)（v3.3）：将全部已上线端点标为 `✅`，`v2.0` 扩展端点统一标为 `v2.0 延后`，并如实标注 `POST /ops/backup-record` 未实施（`v2.0 延后`）；
  - [docs/ui-ux-design-spec.md](ui-ux-design-spec.md)（v3.3）：去掉侧栏与路由表中已落地页的 `*` / `Phase B` 待实施标记；
  - [docs/defense-qa.md](defense-qa.md)：更新 `v1.0-release` 实测非生成代码行数口径（`engine` 2,900 行 / 9.3%、`backend` 14,055 行 / 45.1%、`frontend` 14,210 行 / 45.6%，合计 31,165 行，工程平台占比 **90.7%**）。
- **测试证据**：纯文档更新，未修改任何代码或迁移脚本；已通过关键字扫描与 `api/v1/ops.py`、`router.py` 实态交叉核验。


## 2026-12-26 · 首次推送 GitHub 并修复 CI 非 editable 打包遗漏

- **任务**：创建公开仓库 `MambooZZZ/Medrecon-studio`、推送 `main` 与全部 12 个里程碑标签，并排查首个云端 GitHub Actions CI（run `51825921360`）失败项。
- **发现的问题**：3 个 Job（Engine / Frontend / Compose）全部通过；`Backend Integration Tests (PG 16 + Redis 7)` 37/39 通过，仅 2 个 HTML 报告测试报错 `jinja2.exceptions.TemplateNotFound: 'run_report.html'`——原因是 `backend/pyproject.toml` 未声明 `[tool.setuptools.package-data] app = ["templates/*.html"]`，导致 CI 非 editable `pip install "./backend[dev]"` 未打包 HTML 模板。
- **修正**：在 [backend/pyproject.toml](backend/pyproject.toml) 补齐 `app = ["templates/*.html"]`（经扫描 `backend/app/` 内无其他非 `.py` 资产文件）。
- **测试证据**：待本次提交推送后复跑 GitHub Actions CI 全绿核验。
