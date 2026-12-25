# MedRecon Studio：可复现 CT 三维重建与质控工作台 — 系统架构与数据设计说明书（v3.3 · `v1.0-release` 定稿版）

> [!IMPORTANT]
> **版本声明（v3.3 · `v1.0-release`）**：本架构基于 `docs-v3.1-sealed` 基线经定位 A 收束修订，并已随 **`v1.0-release`（`3d75098`）** 完整落地。**当前数据库已落地 19 张业务表**（`0001` 8 张 + `0002` 5 张 + `0003` 6 张）；原 `0004` Phase C 扩展表（公告栏/收藏/知识库 `pgvector`/模型资产库/AI 模型卡）及全站 1v1 IM 浮窗、LLM 诊疗通道、`trauma_triage` 急救分诊量表已从本期主线移出至 v2.0 可选扩展。

### 定位 A 收束与现实边界说明（`v1.0-release`）
- **定位收束**：统一聚焦「影像后处理 / 医工科研团队的可复现三维重建与质控工作台」；将 `clinical_rule_engine.py` 从急诊创伤分诊重构为基于真实 `spatial_meta`、`node_executions.metrics`、`deid_report` 与 `EvaluationComparison` 的 **`recon_qc_precheck`（交付质控预检）+ `benchmark_protocol`（科研复现预检）**。
- **如实表述架构边界**：
  1. `StorageBackend` 已隔离数据库与 API 层的存储键，但 `tasks_compute.py`、`tasks_ingest.py` 与 `report_builder.py` 当前仍通过 `resolve_path()` 传递本地 `Path` 给 `medrecon_engine`；未来切换 `S3StorageBackend` 时需补充临时文件下载/上传适配层，并非“零改动替换”。
  2. `audit_logs` 当前在应用层保证只追加，尚未叠加数据库级 `REVOKE UPDATE/DELETE` 或触发器。
  3. `patient_service.py` 与 `consultation_service.py` 的防明文 PHI 校验通过正则拦截 15/18 位身份证号与 11 位手机号格式，自由文本里的姓名/住址仍须人工遵守脱敏规范。
  4. `dashboard_service.py` 已在 **5b–6（`3d75098`）下沉为 PostgreSQL `GROUP BY` / `FILTER` / `date_trunc` / `JSONB` 聚合**（O(1) SQL 语句数 ≤ 10 条）。

### v3.0 相对 v2.5 的扩展摘要（依据 ADR-006）

| 维度 | v2.5 底座（已验收，Week 1–3） | v3.0 成熟医院临床平台（Week 4–6 增量演进） |
| :--- | :--- | :--- |
| **产品形态** | 病例列表 → DAG 编排 → 3D 阅片三步重建工具 | 面向医院真实临床协作的**一体化临床影像质控、三维重建与辅助诊疗平台** |
| **角色与数据隔离** | 3 角色（`ADMIN / RESEARCHER / REVIEWER`），全员扁平共享 | **4 角色层级 RBAC（增 `CLINICIAN`）+ 制审分离（SoD）** + **科室/专病项目空间（默认 `SHARED` 不变，按需 `PRIVATE` 白名单隔离）** |
| **临床档案与诊疗** | 仅管理匿名 `Volume` 与 `Run` | 新增**脱敏患者档案（`patients`）**、**临床部位/病种分类字典（`clinical_categories`）**、**临床申请单与综合病历（`clinical_records`）**、**结构化伤情/术前评估与规则参考建议持久化** |
| **质控与协同** | `REVIEWER` 仅只读浏览，无审阅与沟通闭环 | 完整**两道质控门禁**（门禁一：DICOM 脱敏复核放行；门禁二：带 RAS 坐标批注的审阅签收/打回返工）+ **病例图文协同会诊流（PG + 3 s 轮询）** |
| **成果交付与治理** | 仅单文件 STL 与离线 HTML 报告 | 增加**工作台 ECharts 统计看板**、**同 SOP 批量跑批（`batches`）**、**Word `.docx` + 离线 HTML 双格式报告（含医师签核栏）**、**CSV 汇总导出**、**回收站恢复**、**站内通知**、**系统参数字典**与**管理员运维看板** |
| **外部 AI 扩展** | 仅本地经典算子 | 保留零训练门槛经典算子为主体，明确定义**可插拔 ONNX / HTTP 外部 AI 推理适配器契约**（分类/检测/3D 分割/医疗 LLM 均按统一标准接入） |
| **数据模型** | 8 张核心表（`0001_initial_schema.py`） | 保持 8 张核心表不变，通过 `0002` / `0003` 向后兼容迁移演进至 **4 大核心域 19 张业务表（`v1.0-release` 已全部落地）**；原 `0004` Phase C 设想已移出至 v2.0 |

---

## 1. 核心架构取舍与不变红线

| 维度 | v3.0 架构方案 | 放弃了什么 / 为什么 | 答辩工程价值 |
| :--- | :--- | :--- | :--- |
| **影像模态** | 一期聚焦 **CT 单模态**（保留 `modality` 扩展字段） | MRI 无统一物理强度刻度 | 标准 HU 物理刻度保证无监督经典重建可解释、稳定 |
| **文件存储** | `StorageBackend` 抽象层 + `LocalVolumeStorage`（数据库仅存相对 `storage_key`） | MinIO SigV4 透传与 CORS 负担（ADR-003） | 依赖倒置，100% 经后端鉴权与导出审计，可无缝替换 S3/MinIO |
| **异步计算** | Redis + Celery **双队列**：`q_default`（控制面 `advance_run`）/ `q_compute`（入库、算子、评测、跑批） | 多队列复杂路由、Celery Beat、Flower（ADR-001） | 控制面与计算面物理隔离；支持 `--scale worker_compute=2` 现场横向扩容 |
| **状态源与实时通信** | **PostgreSQL 唯一状态真源** + 前端 TanStack Query 分级轮询（活跃 Run `1 s`、会诊消息 `3 s`、通知 `30 s`） | WebSocket / Redis Streams / Redis 取消键 / WebRTC 视频（ADR-005） | 零丢事件、无双写不一致、刷新即恢复；WebRTC 清晰归入 v2.0 院内演进 |
| **算法与几何内核** | `medrecon-engine` 独立 Python 包：算子层纯 `nibabel + scipy + skimage + trimesh + fast-simplification` | 算子层混用 SimpleITK、VTK、WeasyPrint（ADR-002） | 零 Web/DB 耦合、可 CLI 离线批量跑；统一 RAS+ 毫米坐标与确定性哈希写出 |
| **前端架构与视觉** | React 18 + TypeScript + Vite + **Tailwind CSS v4 + `lucide-react` + ECharts + React Flow + `@rjsf/core` + NiiVue 0.46** | Three.js/GLB 双引擎、手写表单与隐蔽右侧浮层菜单 | 常驻左侧专业导航 + 浅色临床壳 + 深炭灰诊断视口；OpenAPI 自动生成全量 TS 类型 |
| **临床规则与报告** | 后端内置**结构化临床评估与规则引擎建议** + 同步生成**离线自包含 HTML** 与 **Word `.docx`**（`python-docx`） | 强绑定高显存本地 LLM 常驻进程（改由可插拔外部适配器接入） | 普通电脑/纯 CPU 即可秒级跑通全流程，同时保留外部 AI/LLM 插件口 |

---

## 2. 总体系统架构图（v3.0 四域分层）

```mermaid
flowchart TD
    subgraph Client["前端临床工作台 (React + TS + Tailwind v4 + ECharts + React Flow + NiiVue 0.46)"]
        NAV["左侧分组导航栏 (+ 帮助与术语) + 顶栏 (项目切换 / 通知铃铛 / 账户安全弹窗)"]
        UI_DASH["临床工作台与 ECharts 统计看板 (待办/趋势/质控率/缓存率)"]
        UI_CLIN["科室项目 / 患者档案 / 临床申请单与病历 / 病例上传与脱敏放行"]
        UI_STUDIO["重建工坊 (SOP模板库 / React Flow + rjsf / 单例与批量跑批)"]
        UI_DIAG["一体化临床阅片与核验台 (NiiVue 2D/3D / 评估表单 / 质控批注 / 会诊讨论)"]
        UI_GOV["系统治理 (回收站 / 导出与审计台账 / 用户与白名单 / 参数字典 / 运维监控)"]
    end

    subgraph CoreAPI["核心后端服务 (FastAPI 分层: api/v1 -> services -> models)"]
        AUTH["认证与安全 (Argon2id + JWT 实时查库 + 4角色RBAC + 白名单守卫 + 登录限流)"]
        CLIN_SVC["临床业务域服务 (项目/患者/分类字典/申请单与病历/评估规则引擎/统计聚合)"]
        COLLAB_SVC["质控与协同服务 (两道门禁/审阅SoD/批注/会诊消息/站内通知/回收站)"]
        ENG_SVC["重建编排服务 (DAG校验/模板版本/批量调度/缓存血缘/同步HTML与Word报告)"]
        FILES["鉴权文件流式下载与导出台账 (StorageBackend -> LocalVolumeStorage)"]
    end

    subgraph AsyncLayer["异步消息与节流层 (Redis)"]
        Q_DEF["q_default: advance_run 控制面推进"]
        Q_COMP["q_compute: 入库脱敏 / 9类核心算子 / 3D对比评测 / 可选外部AI适配"]
        THROTTLE["reconcile:throttle:{run_id} (EX 30s) & login_ratelimit"]
    end

    subgraph Workers["容器化非 root Worker 集群"]
        W_DEF["Default Worker (并发 2~4)"]
        W_COMP["Compute Worker (-c 1, 支持 --scale 扩容)"]
        KERNEL["medrecon-engine 独立算子内核 (零 Web/DB/SimpleITK 依赖)"]
        EXT_AI["可插拔外部 AI 适配器 (v2.0 扩展: ONNX / 远程推理 / 医疗 LLM)"]
    end

    subgraph Persistence["持久化与共享存储"]
        PG[("PostgreSQL (4大域 19张表: 唯一状态与业务真源)")]
        VOL[("共享存储卷 STORAGE_ROOT (.tmp / quarantine / volumes / runs / reports / attachments)")]
    end

    Client -->|"REST API + 分级轮询 (1s / 3s / 30s)"| CoreAPI
    CoreAPI --> PG
    CoreAPI --> FILES
    FILES --> VOL
    CoreAPI --> AsyncLayer
    Q_DEF --> W_DEF
    Q_COMP --> W_COMP
    W_COMP --> KERNEL
    W_COMP -.->|"可选插件接口"| EXT_AI
    Workers --> PG
    Workers --> VOL
```

---

## 3. 端到端临床业务与执行时序图

```mermaid
sequenceDiagram
    actor C as 临床/高年资医师
    actor T as 影像重建技师
    actor R as 质控审阅医师
    participant API as FastAPI 后端
    participant PG as PostgreSQL
    participant Q as Redis + Celery 双队列
    participant FS as 共享存储

    C->>API: 1. 发起临床重建申请单 (项目/患者/部位/临床目的/优先级)
    API->>PG: 写 clinical_records (REQUESTED) + 给技师发站内通知

    T->>API: 2. 上传 DICOM Zip / NRRD / NIfTI 绑定至申请单
    API->>FS: 流式写入 quarantine (防 Zip Bomb/Slip)
    API->>Q: 投递 ingest_volume 至 q_compute
    Q->>FS: 脱敏 + RAS+ int16 确定性落盘 + 按轴预览 + dicom_deid.zip
    Q->>PG: DICOM 置 PENDING_DEID_REVIEW (NRRD/NIfTI 直达 READY)

    opt DICOM 门禁一: 脱敏复核放行
        T->>API: 核对无明文 deid_report 并确认放行
        API->>PG: Volume 置 READY, 申请单置 IMAGING_READY
    end

    T->>API: 3. 选用标准 SOP 模板触发 Run (或批量 Batch)
    API->>PG: 冻结 dag_snapshot, 写 Run/NodeExecutions (PENDING)
    API->>Q: q_default advance_run (先锁 Run 再锁 Node) -> 缓存0ms命中或投递 q_compute
    Q->>FS: 计算落盘 (二次锁校验防僵尸) -> 生成预览与 SPACE=RAS STL
    Q->>PG: Run 收敛 SUCCEEDED + 通知技师

    T->>API: 4. 初检 2D/3D 阅片, 填临床评估触发规则建议, 上传截图并提审
    API->>PG: 创建 review_tasks (PENDING_REVIEW) + 通知质控医师

    R->>API: 5. 门禁二: 双屏核验 + 登记带 RAS 坐标的缺陷批注 / 病例会诊讨论
    alt 发现缺陷打回返工
        R->>API: 提交 REWORK_REQUIRED (必填原因)
        API->>PG: 更新审阅单并通知技师 -> 技师调参重跑 (前序0ms缓存命中) 再次提审
    else 质控通过签收定稿 (校验 SoD: 审阅人 != Run触发人)
        R->>API: 提交 APPROVED + 签核意见
        API->>PG: 锁定定稿状态, 更新 clinical_records 为 APPROVED + 通知申请医师
    end

    C->>API: 6. 生成含签核结论的离线 HTML / Word 报告并下载定稿 STL
    API->>FS: 同步渲染报告落盘并流式返回
    API->>PG: 写入 audit_logs (EXPORT_*) 导出台账
```

---

## 4. 核心机制与医学正确性设计

### 4.1 影像安全入库、质检与 DICOM 脱敏（保留 v2.5 全部红线 + 补门禁一）
- **支持格式**：`.nrrd`、`.nii/.nii.gz`（已验收），`.zip` 打包 DICOM 序列（单次上传 = 1 个 `Volume`，仅提取切片数 ≥ 10 的最多层主 CT 序列，其余记录于 `deid_report.skipped_series`）。
- **流式安全护栏**：`TMPDIR=${STORAGE_ROOT}/.tmp`；单次上传 `≤ 512 MB`；Zip 解压按实际写入字节流实时计数（单文件 `≤ 512 MB`、整包 `≤ 2 GB`、文件数 `≤ 2000`），校验 `target.resolve().is_relative_to(quarantine_dir.resolve())`；`finally` 彻底销毁 `quarantine` 原件。
- **自动质检与防溢出落盘**：检测机架倾斜与层间距不一致；检查 HU 分布（疑似 `[0, 255]` 标 `hu_valid=false` 前端预警）；层厚 `> 3 mm` 标 `thick_slice_warning=true`；`nib.as_closest_canonical` 重定向至 **RAS+**，经 `nan_to_num(-1024) → rint → clip(-32768, 32767)` 转 `int16` 后由 `io.save_nifti_deterministic` 写出。
- **DICOM PS3.15 脱敏与放行门禁**：按 `rules.yaml` 清除直接标识、私有标签及 `file_meta` `(0002,0016)/(0002,0100)/(0002,0102)`；替换 `PatientName="ANON"`；加盐 HMAC-SHA256；非零负向日期偏移 `-(30 + (HMAC_int mod 335))`；一致重映射 UID 并同步更新 `file_meta.MediaStorageSOPInstanceUID` `(0002,0003)`；打包产出可导出 `dicom_deid.zip`。**脱敏完成后进入 `PENDING_DEID_REVIEW`，需技师核对无明文 `deid_report` 后调用放行接口转 `READY`**（也可拒绝置 `REJECTED`）。

### 4.2 坐标系统、确定性 I/O 与几何计量（ADR-002 已验证红线）
1. **纯 `nibabel` 算子层**：`engine/medrecon_engine/core/` 与 `operators/` 严禁 `import SimpleITK` 及任何 Web/DB/Redis 依赖；统一 `(i, j, k)` 数组（RAS+ 下轴位为第 2 轴 `arr[:, :, k]`）与 `4×4` `nibabel` `affine`；读体数据禁用裸 `get_fdata()`，强制 `float32/int16`，掩码 `uint8`。
2. **唯一确定性出口**：所有 `.nii.gz` 经 `io.save_nifti_deterministic` 写出（新建头、`slope=1, inter=0`、`sform=qform` code=1、`DeterministicGzipFile(mtime=0)`）。
3. **网格重建与 STL 互操作**：`EMPTY_MASK` 与 `MESH_TOO_DENSE`（`> 5,000,000` 面）前置拦截；补 1 体素零边界 → `marching_cubes` 不传 `spacing` → 顶点减 1 左乘 `affine` → 负行列式翻转法线 → 抽稀前先记 `pre_decimation_volume_cm3` → `fast_simplification`（`float32/int32`，上限 `300,000` 面）→ 80 字节头写入 `MedRecon binary STL SPACE=RAS`（不以 `solid` 开头，NiiVue 与 3D Slicer 5.12.4 已实测重合）。
4. **按轴独立预览网格**：`new_shape_i = min(old_shape_i, 256)`，`scale_i = old_shape_i / new_shape_i`，保持物理包围盒与中心严格重合（`center_error_mm < 1e-4`）；`nibabel.processing.resample_from_to`（CT 用 `order=1, cval=-1024`，掩码用 `order=0, cval=0`）。

### 4.3 算子内核、DAG 契约与可插拔外部 AI 适配器
- **9 个 Must 算子 + 2 套预设（已验收通过）**：`preprocess.{hu_clip, denoise, isotropic_resample}`、`segment.{threshold_hu, mask_logic, morph_lcc}`、`reconstruct.marching_cubes`、`mesh.{smooth, decimate_and_export}`，以及 `ct_bone_recon`、`ct_lung_recon` 2 套分支汇合预设。
- **DAG JSON 契约**：唯一 `volume_source` 源节点 + `operator` 节点 + `{source_node, source_port, target_node, target_port}` 有向边，经 5 条静态规则编译校验并由 Pydantic 补全默认参数。
- **可插拔外部 AI / ONNX 适配器规范（v1.0-Full 预留 / v2.0 扩展）**：
  - 本地轻量模型通过实现 `BaseOperator`（如 `segment.onnx_infer`）配合模型卡 JSON（声明输入间距、窗宽截断、标签映射与许可证）零侵入接入；
  - 远程 GPU 推理或医疗 LLM 服务（参考外部创伤分类/检测/SwinUNETR/Qwen-SFT 服务架构）通过独立 `ExternalAIServiceAdapter`（配置环境变量地址 + 内网 `X-API-Key` 签名 + 超时降级）调用，**严禁将外部 AI 服务硬编码在业务逻辑中，亦不要求主服务器具备大显存 GPU**。

### 4.4 调度并发、锁顺序与容错（Week 2 实战固化）
- **全局唯一行锁顺序（防死锁红线）**：凡同时涉及 `pipeline_runs` 与 `node_executions` 的事务，**必须始终先 `SELECT ... FOR UPDATE` 锁 `pipeline_runs`，再锁 `node_executions`**（覆盖 `advance_run_tx`、`_mark_node_dispatch_failed`、`execute_node` 认领锁、二次落盘锁与异常收尾）。
- **单向状态机与内容缓存**：节点 `PENDING → QUEUED → RUNNING → SUCCEEDED / FAILED / CANCELLED / SKIPPED`；Run `QUEUED → RUNNING → CANCELLING → SUCCEEDED / FAILED / CANCELLED`；缓存命中 0 ms 克隆逻辑 `artifacts` 与指标（保留根来源 `cache_source_node_id`）。
- **二次锁防僵尸覆盖 & 无 Beat 超时对账**：`execute_node` 落盘前二次加锁核验 `node.status == "RUNNING"` 且 Run 未取消，否则丢弃临时文件；对账由 `advance_run`、API 启动 lifespan 与 `GET /runs/{id}` 的 30 s Redis 节流键三点触发。
- **同 SOP 批量跑批（`batches`）**：`POST /batches` 接收 `template_id`（或 DAG）与 `volume_ids[]`，校验全部病例权限与 `READY` 状态后，在单事务中为每个病例创建独立 `PipelineRun`（绑定同一 `batch_id`），分别投递 `advance_run`，复用全部现有调度、缓存与容错逻辑，零新增队列机制。

### 4.5 离线质控预检、质控审阅与病例级讨论（定位 A 收束）
- **离线确定性重建质控预检引擎（`clinical_rule_engine.py` → `clinical_records.reference_plan`）**：
  - 已于 2026-12-23 移除与离线 3D 重建工具能力错位的 `trauma_triage` 创伤急救分诊量表与 `thoracic_bone_preop` 术前建议文案；
  - 仅基于真实数据库元数据（`volume.spatial_meta`、`volume.deid_report`、`node_executions.metrics`、`EvaluationComparison` 记录数）输出两类确定性工程预检（`< 50 ms`，零外部依赖）：
    - **`recon_qc_precheck`（交付质控预检）**：输出 `PASS / WARN / BLOCK`（涵盖 HU 刻度异常、层厚 `>3 mm`、各向异性比 `>3.0`、3D 打印/强制水密场景 `is_watertight=false` 阻断、面数超限、掩码 vs 抽稀前网格体积偏差 `>5%`）；
    - **`benchmark_protocol`（科研复现预检）**：输出 `READY / PARTIAL / INCOMPLETE`（校验脱敏报告存在性、GT 声明与对比评测关联情况、缓存命中率）。
  - 历史库中旧 `trauma_triage` / `thoracic_bone_preop` 数据在重算时自动规范为 `recon_qc_precheck` 并附加迁移提示。外部 LLM API 通道仅保留字段 `llm_plan: null, llm_status: "DISABLED"` 作为 v2.0 可选预留，本期不接入外部大模型。
- **质控审阅与制审分离（Phase B · `review_tasks` + `review_comments`）**：
  - 技师对 `SUCCEEDED` Run 提审指派 `REVIEWER`（支持多轮 `round_no`）；
  - 审阅员在 NiiVue 阅片器中点击十字线自动捕获 RAS 毫米坐标，登记结构化缺陷批注（`defect_type`、`severity`、`ras_coords`、`content`、可选截图）；
  - 签收通过（`APPROVED`）时后端强校验 **`current_user.id != run.triggered_by`**（`ADMIN` 紧急兜底除外），通过后自动同步更新状态并写入离线报告 ViewModel。
- **病例/运行级质控讨论（Phase B 精简版 · `consultation_messages`）**：
  - 收束聚焦围绕 `RECORD` / `PROJECT` 的图文质控讨论（PG 持久化 + 面板打开时 `3 s` 增量轮询），确保返工沟通与具体 Run 溯源对应；原设想的全局浮动 1v1 私聊、院内大群聊、60 s 语音条、`@提及` 与 2 分钟撤回延后至 v2.0。

### 4.5.1 已移出本期主线的原 Phase C 设想（归入 v2.0 可选扩展）
以下模块不再纳入本期迭代与 `0004` 迁移规划：三维模型资产库、一键快捷重建台、独立报告交付中心、AI 模型与推理插件中心、`pgvector` RAG 临床知识库（注：当前 `postgres:16-alpine` 镜像不含 `pgvector`）、科室公告栏、专科急诊量表库、个人中心收藏/偏好、CSV 批量导入用户及受鉴权内网二维码。

### 4.6 4 角色层级 RBAC、项目白名单与安全防线
- **4 角色层级模型（NIST RBAC1）**：`ADMIN` > `RESEARCHER` / `REVIEWER` > `CLINICIAN`（`REVIEWER` 继承 `CLINICIAN` 提单与查看定稿能力，独占医学质控签收权；`users.role` 保持单列）。
- **项目可见性双模式（默认共享不变）**：`projects.visibility` 默认 `'SHARED'`（预置 `code="default"` 项目亦为 `'SHARED'`）；当项目设为 `'PRIVATE'` 时，所有查询（病例、患者、申请单、Run、审阅、会诊、产物文件下载）统一走 `ensure_project_access(db, user, project_id)` 守卫：仅 `ADMIN` 与 `project_members` 白名单成员允许访问，否则列表隐藏、直连返回 `403 Forbidden` 并写审计日志。
- **安全加固**：Argon2id 密码哈希；JWT 每次查库核验 `is_active`；登录接口按 IP/用户名防爆破限流（Redis 计数，5 分钟 5 次失败返 `429`）；离线 HTML（Base64 内联图 + CSS）与 Word `.docx`（`python-docx` 图文混排）均在后端同步生成并落盘为受鉴权 `Artifact`，下载强制记入 `audit_logs`。

---

## 5. 完整数据模型设计（PostgreSQL：4 大核心域 19 张表，`v1.0-release` 已全部落地）

### 5.1 域划分与迁移演进路线

| 迁移批次 | 迁移脚本 | 新增/演进内容 | 累计表数与兼容性 |
| :--- | :--- | :--- | :--- |
| **已落地（Week 1）** | `0001_initial_schema.py` | **域一（核心影像与重建引擎，8 张表）**：`users`、`volumes`、`pipeline_templates`、`pipeline_runs`、`node_executions`、`artifacts`、`evaluation_comparisons`、`audit_logs` | **8 张表**；基线（不可修改） |
| **已落地（Week 4b · Phase A）** | `0002_clinical_archive_and_projects.py`（修订号 `0002_clinical_archive`） | **域二（组织、患者与临床档案，5 张表）**：`projects`、`project_members`、`patients`、`clinical_categories`、`clinical_records`；并向 `users`、`volumes`、`pipeline_templates` 添加带默认值的可空/默认列（自动初始化 `default` 共享项目与预置分类，回填已有 `volumes`） | **累计 13 张表**；100% 向后兼容，Week 1–4a 测试零修改全绿 |
| **已落地（Week 5a · Phase B）** | `0003_qc_collab_and_governance.py`（修订号 `0003_qc_collab_governance`） | **域三（质控与讨论，3 张表）**：`review_tasks`、`review_comments`、`consultation_messages`（仅 `RECORD\|PROJECT` 精简列）；**域四（批量与治理，3 张表）**：`batches`、`notifications`、`system_settings`；`pipeline_runs` 增 `batch_id`（可空）与 `review_status`（默认 `'NONE'`） | **累计 19 张表（当前库实际状态）**；所有新列可空或带默认值 |
| **已移出本期（v2.0 可选）** | 原 `0004_platform_extensions.py`（未创建） | 原设想表：`model_assets`、`ai_model_cards`、`knowledge_docs`、`announcements`、`user_favorites` | 本期不建表，保留文档备查 |

### 5.2 核心实体关系图（ER Diagram）

```mermaid
erDiagram
    users ||--o{ project_members : joins
    projects ||--o{ project_members : whitelists
    projects ||--o{ patients : groups
    projects ||--o{ volumes : owns
    projects ||--o{ clinical_records : organizes
    projects ||--o{ batches : groups

    patients ||--o{ volumes : links
    patients ||--o{ clinical_records : has
    clinical_categories ||--o{ clinical_records : classifies

    volumes ||--o{ artifacts : owns
    volumes ||--o{ pipeline_runs : targets
    volumes ||--o{ clinical_records : attaches
    pipeline_templates ||--o{ pipeline_runs : instantiates
    batches ||--o{ pipeline_runs : contains
    pipeline_runs ||--o{ pipeline_runs : rerun_of
    pipeline_runs ||--o{ node_executions : contains
    node_executions ||--o{ artifacts : produces
    artifacts ||--o{ evaluation_comparisons : compares

    pipeline_runs ||--o{ review_tasks : reviewed_by
    clinical_records ||--o{ review_tasks : tracks
    review_tasks ||--o{ review_comments : collects
    clinical_records ||--o{ consultation_messages : discusses

    users ||--o{ notifications : receives
    users ||--o{ audit_logs : generates

    projects {
        uuid id PK
        string code UK
        string name
        string department
        text description
        string visibility "SHARED(默认) | PRIVATE"
        uuid created_by FK
        timestamp created_at
        timestamp deleted_at
    }

    project_members {
        uuid project_id PK
        uuid user_id PK
        uuid added_by FK
        timestamp created_at
    }

    patients {
        uuid id PK
        uuid project_id FK
        string anon_code UK "脱敏匿名患者号, 严禁明文PHI"
        string display_alias "如 患者-A01"
        string gender "M | F | U"
        string age_group "如 40-49岁"
        string care_status "ACTIVE | COMPLETED | DISCHARGED"
        text notes
        uuid created_by FK
        timestamp created_at
        timestamp deleted_at
    }

    clinical_categories {
        uuid id PK
        string code UK
        string name "如 肋骨骨折 / 肺部结节 / 胸椎重建"
        string anatomy_region
        text description
        boolean is_active
        int sort_order
        timestamp created_at
    }

    clinical_records {
        uuid id PK
        string record_no UK "临床单号如 CR-20261221-0001"
        uuid project_id FK
        uuid patient_id FK "可空"
        uuid volume_id FK "可空, 入库后绑定"
        uuid category_id FK "可空"
        uuid primary_run_id FK "最终/当前主重建Run, 可空"
        uuid requester_id FK
        string anatomy_region
        string clinical_purpose
        string priority "NORMAL | URGENT"
        string status "REQUESTED|IMAGING_READY|RECONSTRUCTING|IN_REVIEW|APPROVED|DELIVERED|CLOSED"
        jsonb clinical_assessment "结构化评估/分级/关注点"
        text findings_markdown "临床分析结论"
        jsonb reference_plan "规则引擎参考建议与免责声明"
        timestamp created_at
        timestamp updated_at
        timestamp deleted_at
    }

    review_tasks {
        uuid id PK
        uuid run_id FK
        uuid record_id FK "可空"
        uuid submitted_by FK
        uuid assignee_id FK
        int round_no "审阅轮次"
        string status "PENDING_REVIEW | IN_REVIEW | REWORK_REQUIRED | APPROVED"
        text decision_note
        uuid reviewed_by FK "可空, 校验 != run.triggered_by"
        timestamp reviewed_at
        timestamp created_at
    }

    review_comments {
        uuid id PK
        uuid review_task_id FK
        uuid author_id FK
        string defect_type "TABLE_RESIDUAL | HOLE | VESSEL_LEAK | OFFSET | OTHER"
        string severity "MINOR | MAJOR_REWORK"
        jsonb ras_coords "[x_mm, y_mm, z_mm]"
        text content
        uuid screenshot_artifact_id FK "可空"
        timestamp created_at
    }

    consultation_messages {
        uuid id PK
        string scope_type "RECORD | PROJECT"
        uuid scope_id "关联委托单或项目 ID"
        uuid sender_id FK
        string msg_type "TEXT | IMAGE | SNAPSHOT_REF"
        text content
        uuid attachment_artifact_id FK "可空"
        timestamp created_at
    }

    batches {
        uuid id PK
        uuid project_id FK
        uuid template_id FK "可空"
        string name
        int total_count
        uuid created_by FK
        timestamp created_at
    }

    notifications {
        bigint id PK
        uuid user_id FK
        string type "INGEST | RUN | REVIEW | CONSULT | SYSTEM"
        string title
        text content
        string link_path
        boolean is_read
        timestamp created_at
    }

    system_settings {
        string key PK
        jsonb value
        text description
        uuid updated_by FK
        timestamp updated_at
    }
```

> 其余 8 张核心表（`users`、`volumes`、`pipeline_templates`、`pipeline_runs`、`node_executions`、`artifacts`、`evaluation_comparisons`、`audit_logs`）详见 `0001_initial_schema.py` 及下述增量列：
> - `users` 新增：`display_name`、`department`、`avatar_storage_key`、`preferences`（JSONB：默认窗宽窗位/掩码配色/通知开关）、`token_valid_after`（可空时间戳，用于“退出所有设备”与管理员“强制下线”即时使旧 JWT 失效；`role` 枚举扩展支持 `CLINICIAN`）；
> - `consultation_messages`（Phase B 精简版）：仅围绕 `RECORD` / `PROJECT` 维度留存质控讨论（`recalled_at` / `mentions` 等 IM 撤回与 `@提及` 列延后至 v2.0，本期不启用）；
> - `volumes` 新增：`project_id`（默认指向 `default` 项目）、`patient_id`（可空）、`category_id`（可空）、`anatomy_region`、`clinical_purpose`、`priority`（默认 `'NORMAL'`）、`tags`（JSONB），状态扩展 `PENDING_DEID_REVIEW`、`REJECTED`；
> - `pipeline_templates` 新增：`description`、`is_active`（默认 `True`）、`tags`（JSONB）；
> - `pipeline_runs` 新增：`batch_id`（可空 FK）、`review_status`（默认 `'NONE'`）；
> - **原 Phase C 设想表（已移至 v2.0，本期不建）**：`model_assets`、`ai_model_cards`、`knowledge_docs`（含 `pgvector`）、`announcements`、`user_favorites`。

---

## 6. Monorepo 目录结构规划（v3.0）

```text
Medrecon-studio/
├── README.md                         # 项目全景简介、快速启动与文档索引
├── AGENTS.md                         # AI 协作硬红线（对齐 v3.0 与 ADR-001~006）
├── .env.example / .gitattributes / .gitignore
├── datasets/manifest.yaml            # 公开 CT 清单、许可证与 SHA-256
├── engine/                           # 独立算法与几何内核（零 Web/DB/SimpleITK 算子）
│   └── medrecon_engine/
│       ├── core/                     # io, preview, geometry, metrics, registry, dag, types, exceptions
│       ├── deid/                     # ingest.py + rules.yaml + dicom_deid.py
│       ├── operators/                # preprocess, segment, reconstruct, mesh (9 Must 算子)
│       ├── evaluation/               # 3D dice/iou, 网格几何对比
│       ├── presets.py & cli.py
│       └── tests/                    # 黄金几何、入库、算子、DAG/CLI 与分层卫生测试
├── backend/
│   ├── alembic/versions/             # 0001_initial_schema, 0002_clinical_archive..., 0003_qc_collab...
│   ├── app/
│   │   ├── core/                     # config, db, security, storage, errors, logging, rate_limit
│   │   ├── models/                   # 4 大域 19 张 SQLAlchemy 2.0 ORM 模型
│   │   ├── schemas/                  # auth, common, volume, pipeline, clinical, review, collab, ops
│   │   ├── services/                 # auth, project, patient, category, clinical_record, rule_engine,
│   │   │                             # volume, dag_compiler, cache_resolver, orchestrator, run, batch,
│   │   │                             # evaluation, lineage, review, consultation, notification,
│   │   │                             # report_builder (HTML+DOCX), dashboard, recycle_bin, audit, ops
│   │   ├── api/v1/                   # 按业务域拆分的清晰路由模块
│   │   └── workers/                  # celery_app, tasks_ingest, tasks_orchestrate, tasks_compute, tasks_eval
│   └── tests/                        # PG+Redis 集成测试、RBAC/SoD/白名单测试、脱敏与报告测试
├── frontend/src/
│   ├── api/                          # openapi-typescript 自动生成的 schema.d.ts 与 client.ts
│   ├── components/                   # ui/ (Button, Badge, Card, Modal, ConfirmDialog, Table, EmptyState) + layout/ (SidebarLayout, TopBar)
│   ├── features/                     # auth, dashboard, projects, patients, clinical, volumes, pipeline,
│   │                                 # viewer (NiiVue 0.46), comparison, review, consultation, admin
│   └── pages/                        # 按导航域组织的全部页面
├── deploy/                           # docker-compose.dev.yml, docker-compose.yml, nginx/default.conf, Dockerfile.*
├── scripts/                          # spike_coords.py, seed_users.py, seed_datasets.py, seed_presets.py, make_mock_phi_dicom.py
└── docs/
    ├── srs.md                        # 软件需求规格说明书 (v2.0)
    ├── architecture.md               # 系统架构与数据设计说明书 (v3.0, 本文)
    ├── api-contract.md               # 接口契约与外部 AI 插件规范
    ├── ui-ux-design-spec.md          # UI/UX 视觉、布局、交互与文案规范
    ├── test-plan.md                  # 测试策略、基线证据与验收门禁
    ├── deployment-and-ops.md         # 部署、运维、扩容与排障手册
    ├── domain-glossary.md            # 医学影像与临床质控术语表
    ├── defense-qa.md                 # 答辩高频追问与 5 分钟演示剧本
    ├── ai-workflow-log.md            # AI 辅助软件工程开发日志
    ├── assets/                       # NiiVue 与 3D Slicer 交叉验证存档截图
    └── adr/                          # ADR-001 ~ ADR-006 完整架构决策记录
```

---

## 7. 后续迭代路线（基于已完成 Week 1–3）

| 阶段 | 核心目标 | 交付物 | 阶段验收门禁 |
| :--- | :--- | :--- | :--- |
| **Week 1–3（已完成）** | 几何验证 + 引擎/调度底座 + 前端编排与 3D 阅片 | 9 Must 算子、2 预设、双队列缓存调度、React Flow + RJSF + NiiVue + Tailwind v4 浅色医疗风 | `engine` 21/21、`backend` 20/20、Docker 双 Worker 实跑与 7 页浏览器 E2E 全绿 |
| **Week 4a（核心闭环收尾）** | 补齐 v1.0-Core 剩余核心闭环 | PG 单源取消（`CANCELLING`）与重跑、GT Dice/IoU 对比与叠色、血缘图、截图上传与同步离线 HTML/Word 报告、DICOM 脱敏与 `dicom_deid.zip`、用户管理与审计日志 | 取消/重跑/GT 对比集成测试全绿；离线 HTML 与 `.docx` 报告打开无裂图；虚构 PHI 脱敏零明文残留 |
| **Week 4b（临床平台大改 Phase A）** | 落地成熟医院业务骨架与导航重构 | `0002` 迁移（`projects`、`project_members`、`patients`、`clinical_categories`、`clinical_records` + 4 角色 `CLINICIAN`）；左侧分组导航栏 + 顶栏项目切换；**角色化工作台与 ECharts 统计看板**；患者/分类字典/临床申请单与规则引擎参考建议持久化 | `PRIVATE` 项目非成员访问返 `403`，默认 `SHARED` 零破坏；工作台 ECharts 看板实时反映数据库统计；Week 1–3 全量测试持续全绿 |
| **Week 5a（Phase B · 已完成，`week5a-qc-loop` + `d40a954`）** | 补齐两道质控门禁、病例级质控讨论、双格式报告与工程治理 | `0003` 迁移（`review_tasks`、`review_comments`、`consultation_messages`〔仅 `RECORD`/`PROJECT`〕、`batches`、`notifications`、`system_settings`）；门禁一 DICOM 脱敏复核放行；**门禁二质控审阅（RAS 坐标批注 + SoD 制审分离 + 转派/打回返工）**；统一 `ReportContext` ViewModel（离线 HTML + Word `.docx`）；同 SOP 批量跑批、CSV 对比汇总导出、回收站恢复、账户安全弹窗、静态 `/help` 与只读 `/admin/ops` 看板 | `engine` 27/27、`backend` 37/37、混合环境 4 角色浏览器 E2E 零错误通过 |
| **Week 5b–6（生产交付与发布 · 已完成，`v1.0-release`）** | 全栈容器化、CI、Dashboard SQL 下沉与真实 CT GT 基准 | 生产 `deploy/docker-compose.yml`（Nginx `512m` + `${MEDRECON_HTTP_PORT:-8080}:80` + `--scale worker_compute=2`）、`.github/workflows/ci.yml`、`dashboard_service.py` SQL 聚合下沉；`coronacases_001` 真实 CT GT 基准（3D Dice `0.9629`、`51.78 s`）；文档定稿 | `engine` 27/27、`backend` 39/39、生产 Compose 冷启动/扩容/故障隔离与 `:8080` 全链路浏览器 E2E 通过 |
