# AGENTS.md — MedRecon Studio AI 协作规范（v3.1 封版）

本文件是所有 AI 编程会话的硬约束。核心依据：[docs/architecture.md](docs/architecture.md)（**v3.1 正式封版**，标签 `docs-v3.1-sealed`，经 [ADR-006](docs/adr/006-clinical-platform-expansion.md) 受控演进）、[docs/srs.md](docs/srs.md)（v2.1 封版）、[docs/api-contract.md](docs/api-contract.md) 与 [docs/ui-ux-design-spec.md](docs/ui-ux-design-spec.md)。若规范与文档冲突，以最新 ADR 与架构文档为准，并先停下提醒用户确认。

## 0. 工作方式与演进纪律

- 按“规格 → 接口 → 单测 → 实现”推进；每个模块完成后必须附带真实测试证据。
- 每次任务在 `docs/ai-workflow-log.md` 追加一条：`任务 → 提示词要点 → 产出 → 发现的问题 → 修正 → 测试证据`。
- **严守封版边界、不得擅自扩大范围**：禁止引入本期排除项（MRI、Three.js/GLB、MinIO、WebSocket/SSE、WebRTC、Refresh Token、物理 GC、多序列自动拆分、常驻本地大模型进程、绩效 OA、自由自助注册+短信找回、i18n/自由拖拽看板、独立网盘、全局搜索 `Ctrl+K`、病例时间线 Timeline）。
- **向后兼容迁移红线**：严禁修改已落地的 `0001_initial_schema.py`；v3.0 业务表统一通过增量 Alembic 迁移（`0002` / `0003`）引入，新列一律可空或带默认值；不传 `project_id` 时自动归入预置 `default (SHARED)` 项目，**Week 1–3 全量测试必须零修改持续全绿**。
- 如需在 v3.0 规划之外再新增表、状态、Redis 键或队列，须先停下说明理由并补 ADR。

## 1. 分层红线

- `engine/medrecon_engine/` **禁止**依赖 FastAPI、SQLAlchemy、Celery、Redis 或任何 `backend/` 业务模型（如 `projects`/`patients`/`reviews`）；必须始终能经 `python -m medrecon_engine run` 独立离线运行。
- `backend/app/api/` 只做请求校验、权限守卫与调用 `services/`；业务逻辑放在 `services/`；数据访问经 `models/`。
- 文件读写一律经 `StorageBackend`；数据库只存规范化的相对 `storage_key`，禁止存绝对路径。
- **PostgreSQL 是唯一业务状态真源**（含取消过渡态 `CANCELLING`、审阅流转、站内通知与病例会诊消息）。Redis 仅用作 Celery Broker、`reconcile:throttle:{run_id}` 节流键及登录防爆破限流计数器，禁止新增其他业务状态键。

## 2. 坐标与 I/O 红线（医学正确性，ADR-002）

- 所有持久化的体数据、掩码、网格统一为 **RAS+ 毫米**世界坐标。
- **算子层（`engine/medrecon_engine/core/` 与 `operators/`）禁止 `import SimpleITK`**。`SimpleITK` / `pydicom` / `pynrrd` 仅允许在入库与脱敏层（`deid/` 与 `tasks_ingest`）使用。
- affine 只从 nibabel `img.affine` 读取；数组轴序固定为 `(i, j, k)`，RAS+ 下轴位切片为第 2 轴 `arr[:, :, k]`。
- 禁止裸调 `img.get_fdata()`（默认 `float64`）；读取必须显式 `dtype=np.float32`，掩码一律 `uint8`。
- 所有 `.nii.gz` 必须经 `io.save_nifti_deterministic` 写出（新建头、`set_slope_inter(1, 0)`、同步 `sform/qform`、gzip `mtime=0`）。禁止直接调用 `nib.save` 或 `sitk.WriteImage`。
- 转 `int16` 前必须执行 `nan_to_num(-1024) → rint → clip(-32768, 32767)`。
- 重采样统一使用 `nibabel.processing.resample_from_to`：CT 用 `order=1, cval=-1024`，掩码用 `order=0, cval=0`。
- `marching_cubes` 不传 `spacing`；补 1 体素零边界后顶点减 `1` 再左乘 affine；`det(affine[:3,:3]) < 0` 时调用 `mesh.invert()`。
- 二进制 STL 80 字节头写入 `MedRecon binary STL SPACE=RAS`，**绝不能以 `solid` 开头**。

## 3. 算子与缓存红线（ADR-004）

- 算子行为、默认参数或输出格式有任何变化，**必须升级 `BaseOperator.version`**，否则缓存会返回旧结果。
- 算子参数用 Pydantic 模型定义，带中文描述与物理单位后缀（`_mm`、`_mm3`、`_hu`）。
- `segment.morph_lcc` 默认 `remove_border_axes="none"`，仅肺实质节点显式使用 `"xy"`。
- 业务错误必须抛出可读错误码（如 `EMPTY_MASK`、`MESH_TOO_DENSE`、`VOLUME_TOO_LARGE`），禁止把底层堆栈直接返给前端。

## 4. 调度与并发红线（ADR-001）

- **全局统一行锁顺序（防死锁）**：凡同时锁定 `pipeline_runs` 与 `node_executions` 的事务，**必须始终先 `FOR UPDATE` 锁 `pipeline_runs`，再锁 `node_executions`**。
- `advance_run` 在 `FOR UPDATE` 事务内推进状态；任务 `apply_async` 必须在事务提交**之后**执行，并逐节点单独捕获 Broker 异常。
- `execute_node` 认领时校验 `status == QUEUED`；落盘提交前必须**再次加锁**校验 `status == RUNNING` 且 Run 未被取消，否则丢弃临时文件。
- 超时对账只处理 `RUNNING` 超时，不做 `QUEUED` 自动重发；状态机只前进不回退，重试 = 基于同快照新建 Run。

## 5. 前端与 UI/UX 红线（对齐 `docs/ui-ux-design-spec.md`）

- 坚持“清爽浅色医疗业务壳（`#f6f8fb` / `#ffffff`）+ 深炭灰诊断视口（`#0b0f17` / `#070a10`）”分区；所有面向用户的状态、按钮与报错必须简体中文化；路由统一小写 `kebab-case`。
- NiiVue 0.46：保持 `setInterpolation(false)`；掩码用 `nv.volumes[i].setColormapLabel(cmap)`（含索引数组 `I`）；开启 `setRadiologicalConvention(true)` 与 `setMeshThicknessOn2D(2.0)`；无网格时显式 `await nv.loadMeshes([])`；十字线坐标用 `Array.from(data.mm.slice(0, 3), (v) => Number(v).toFixed(2))`。
- 复用单一 `Niivue` 实例；Blob URL 须在 `await` 加载完成后才 revoke；阅片加载仅依赖不可变 `artifact.id`，不依赖轮询刷新对象引用；ECharts 实例卸载时必须调用 `chart.dispose()`。
- API 类型仅由 `openapi-typescript`（`npm run gen:api`）自动生成，禁止手写重复接口类型。

## 6. 临床合规、权限与安全红线

- 采用 4 角色层级 RBAC（`ADMIN / RESEARCHER / REVIEWER / CLINICIAN`），`get_current_user` 每次请求查库核验 `is_active` 与最新 `role`。
- 所有归属项目的查询与文件下载必须经 `ensure_project_access` 校验（默认 `SHARED` 项目保持全员可见不变，`PRIVATE` 项目仅 `ADMIN` 与 `project_members` 白名单放行，否则 `403` 并写审计）。
- 门禁二签收定稿必须强校验**制审分离（SoD）**：`current_user.id != run.triggered_by`（`ADMIN` 紧急兜底除外）。
- 患者档案严禁录入明文姓名/身份证号/手机号；日志、`deid_report`、审计详情中**禁止**出现任何原始 PHI 明文；DICOM 重映射 `SOPInstanceUID` 时必须同步更新 `file_meta.MediaStorageSOPInstanceUID`。
- 密钥与外部 AI 地址一律从环境变量读取；`.env` 不得提交到仓库。
