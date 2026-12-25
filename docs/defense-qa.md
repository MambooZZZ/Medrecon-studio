# MedRecon Studio — 答辩高频追问预案与 5 分钟演示剧本（定位 A 收束版）

---

## 一、答辩高频追问预案（精选 11 题）

### 1. 你的项目解决什么真实问题？和“给医学算法套个网页壳”有什么区别？
**答**：我们聚焦**影像后处理技师、医工科研团队与教学协作（定位 A）**在日常 CT 三维重建里的 4 个真实工程痛点：① 桌面软件（如 3D Slicer）手工步骤不留痕、改参返工难复现；② LPS/RAS+ 坐标混用容易静默镜像翻转或体积失真；③ 原始 DICOM 直接拷贝易泄露 PHI 隐私且缺乏角色交接与审核留痕；④ 单机重算阻塞电脑、导出前缺乏水密/层厚/HU 等标准化质量检查。  
平台把 `medrecon-engine` 算子内核包进完整的**可复现、可审计工程闭环**：不可变 Run 快照 + 节点级内容缓存、两道质控门禁（DICOM 放行 + RAS 坐标批注与制审分离签收）、批量跑批、项目白名单隔离、4 角色 RBAC、3D Dice/IoU 对比评测与 CSV 汇总、离线 HTML / Word `.docx` 双格式报告与离线质控预检引擎（截至 `v1.0-release`，按非生成源码行数计：`engine/medrecon_engine` **2,900 行 / 9.3%**、`backend/app` **14,055 行 / 45.1%**、`frontend/src` **14,210 行 / 45.6%**，工程平台代码总计 31,165 行，占比 **90.7%**）。

### 2. 为什么中期复盘后主动砍掉了创伤急救量表、全站私聊浮窗、RAG 和公告栏？
**答**：我们复盘发现原 v3.1 规划曾参考医院辅助诊断平台，混入了**与工具能力错位**的急诊抢救功能（例如“张力性气胸 → 静脉补液/抢救通道”，但真实急诊论秒处理，不会等离线 DAG 重建 40 秒）以及偏医院 OA 的边缘功能（群聊/私聊/公告栏/`pgvector` RAG）。  
因此我们主动收束回定位 A：将急救量表重构为**基于真实 `spatial_meta` / `metrics` / `deid_report` / `evaluations` 的离线质控预检引擎（`recon_qc_precheck` / `benchmark_protocol`）**，将与核心痛点无关的模块明确后置到 v2.0。**做减法是为了让每个功能都精准对应真实痛点。**

### 3. 为什么设计 4 个角色？如何防止越权和自己审自己？
**答**：按真实协作分工设计 4 个角色（保留数据库枚举兼容）：`ADMIN`（管理员）、`RESEARCHER`（重建技师，上传/编排/重建/评测）、`REVIEWER`（质控审阅员，核验阅片与后续门禁二签收）、`CLINICIAN`（需求发起方，如临床或课题成员，建档脱敏受试者、发起委托单并查看授权结果）。  
所有接口每次请求查库核验 `is_active` / 最新 `role` / `token_valid_after`；私有项目通过 `ensure_project_access` 强制白名单隔离（非成员直连返 `403` 并记审计）；门禁二签收已强校验制审分离（SoD：`current_user.id != run.triggered_by`，违者返 `409 SOD_VIOLATION`，仅 `ADMIN` 应急兜底并写审计）。

### 4. 为什么要做成 Redis + Celery 双队列异步架构？
**答**：单次 CT 三维重建耗时 30~60 秒以上，同步 HTTP 会阻塞和超时。我们按**控制面（`q_default`，毫秒级 DAG 推进）与计算面（`q_compute`，CPU 密集算子，固定 `-c 1` 防 OOM）**隔离两类队列，确保计算满载时调度与页面操作丝毫不卡顿；并支持按需横向扩容计算节点（`worker_compute`）与超时自愈。

### 5. 实战中遇到过什么真实并发/工程问题？怎么解决的？
**答**：主要有 4 个已记录在 [ai-workflow-log.md](ai-workflow-log.md) 中的真实踩坑：
1. **PostgreSQL 死锁**：第 2 周双 Worker 并发跑分支汇合模板时捕获 `DeadlockDetected`——原因是 `advance_run_tx` 与 `execute_node` 行锁顺序相反。全局固化**先锁 `pipeline_runs`，再锁 `node_executions`** 后彻底消除，并有并发集成测试守护。
2. **`nibabel 5.5` 头信息行为**：回读文件时内存 `header.get_slope_inter()` 返回 `(None, None)`，经字节级核查确认磁盘 `[112:120]` 已写入 `(1.0, 0.0)`，缩放参数被移入 `dataobj.slope/inter`。
3. **NiiVue 0.46 API 细节**：掩码须调 `nv.volumes[i].setColormapLabel(cmap)`（含索引数组 `I`）；默认 `meshThicknessOn2D=Infinity` 会导致 2D 切片叠满全胸廓网格，需设 `2.0`；`data.mm` 是 4 元齐次 `Float32Array`；`setInterpolation(false)` 表示关闭最近邻插值（启用线性平滑）。
4. **Alembic 修订号截断**：`alembic_version.version_num` 默认 `VARCHAR(32)`，34 字符修订号报错后缩短为 `0002_clinical_archive`。

### 6. 为什么用 PostgreSQL 单源状态 + 分级轮询，而不用 WebSocket 和 Redis 取消键？
**答**：详见 [ADR-005](adr/005-polling-and-pg-single-source.md)。PG 单源消除了双写不一致、Redis 重启丢取消信号与 WebSocket 断线补发三大风险。非终态 Run 详情页每 `1 s` 轮询，终态自动停询，刷新即恢复；算子内每 `2 s` 节流查 PG 主键耗时 `< 0.3 ms`。

### 7. 怎么保证三维模型的空间位置和物理体积是真的准确，而不是“看起来像”？
**答**：三层客观证据链（见 [ADR-002](adr/002-ras-coordinates.md)）：
1. **黄金几何单测**：半径 `20 mm` 球体在各向同性、各向异性（`0.7×0.7×2.5 mm`）和负行列式反射矩阵（`det=-1`）下，体积误差均 `< 2%`；
2. **纯 `nibabel` 算子层 + 按轴预览公式**：避免 ITK（LPS / `z,y,x`）与 NIfTI（RAS+ / `i,j,k`）混用翻转，预览图中心偏差 `0.0 mm`；
3. **跨工具与真实 CT 公开 GT 实测**：`SPACE=RAS` 二进制 STL 已与 `raw.preview.nii.gz` 分别拖入 NiiVue 0.46 与 3D Slicer 5.12.4 交叉核对（截图存档在 `docs/assets/`）；在公开真实 CT 数据集 `coronacases_001`（Zenodo 3757476，`512×512×301`）上，内置 `ct_lung_recon` 纯 CPU 离线 `51.78 s` 达成 **3D Dice = `0.9629`、3D IoU = `0.9285`**（GT `3319.69 cm³` vs 预测 `3462.00 cm³`，误差 `+4.29%`）。同时如实记录：真实肺/骨网格局部碎块可能导致 `is_watertight=false`，系统保留掩码体素体积并允许网格体积为空、由质控预检对 `PRINT_3D` 非水密给出 `BLOCK` 阻断预警。

### 8. 为什么内容寻址缓存不会返回错误或过期结果？
**答**：`cache_key` 覆盖 `operator_id`、`operator_version`、经 Pydantic 补全默认值后的规范化参数 JSON 与全部输入产物的 `sha256`；所有 `.nii.gz` 经 `DeterministicGzipFile(mtime=0)` 写出；命中前校验所属 Run/Volume 未软删且物理文件与预览文件均存在；规范强制算子行为变更必升 `version`。  
**两组实测数据（不同场景勿混淆）**：
- 第 2 周 Docker 双队列端到端测试（`smooth_1.iterations`: `10 → 15`）：全量 **`56.70 s` → `7.27 s`**（7/9 节点 `0 ms` 缓存命中）；
- 第 3 周前端工作台“载入改参再跑”（`smooth_1.iterations`: `10 → 18`）：全量 **`56.70 s` → `8.20 s`**（7/9 节点 `0 ms` 缓存命中）。

### 9. 既然转成了 NIfTI，DICOM 脱敏还有什么实际价值？
**答**：① 上传原件只落隔离区，处理结束在 `finally` 立即销毁，原始 PHI 不入库也不入日志；② 严格按 DICOM PS3.15 规则清理头字段/私有标签、加盐 HMAC-SHA256、非零负向日期偏移（`30~364` 天）并同步更新 `file_meta.MediaStorageSOPInstanceUID` `(0002,0003)`，产出可导出的 `dicom_deid.zip`；③ 下载受 RBAC（仅 `ADMIN`/`RESEARCHER`）与项目白名单保护并记 `EXPORT_DICOM_ZIP` 审计。*注*：受试者自由文本表单的防明文校验目前为正则拦截 15/18 位身份证与 11 位手机号，姓名与住址仍须人工遵守脱敏规范。

### 10. 为什么不用 MinIO？真要换 S3/对象存储需要改什么？
**答**：详见 [ADR-003](adr/003-storage-backend-abstraction.md)。本地共享卷避免了容器内外 SigV4 Host 透传与 CORS 复杂性，并让下载 100% 经过 FastAPI 鉴权与导出审计。`StorageBackend` 已隔离了数据库与业务层（只存相对 `storage_key`），**如实说明边界**：当前 `tasks_compute.py`、`tasks_ingest.py` 和 `report_builder.py` 仍通过 `resolve_path()` 获取本地 `Path` 传给算子内核，未来接入 `S3StorageBackend` 时需补充临时文件下载/上传适配层（数据库与 API 契约无需改造）。

### 11. 经典阈值算子的局限是什么？如果以后接入深度学习分割模型怎么做？
**答**：经典 HU 阈值擅长标准 CT 的骨骼/肺实质（可解释、纯 CPU 无需显存、零训练门槛），但在**骨质疏松薄皮质断裂、金属高亮伪影、呼吸运动重影、软组织粘连**场景下需要人工复核与调参——这也是质控预检引擎显式提示这些风险的原因。  
未来接入新算法（如轻量 ONNX 分割）只需在 `medrecon-engine` 中继承 `BaseOperator` 并用 `@register_operator` 注册，提供带中文描述与单位的 Pydantic 参数模型，后端 `/operators` 与前端 React Flow/RJSF 表单即可自动识别。

---

## 二、5 分钟现场答辩演示剧本（定位 A · `v1.0-release` 全栈已落地）

| 时间 | 角色与页面 | 演示动作与解说重点 |
| :---: | :--- | :--- |
| **0:00–0:45** | **管理员 (`admin`)** → `/dashboard`、`/admin/projects`、`/admin/ops` | 展示 SQL 聚合下沉后的工作台 KPI 与 2×2 ECharts 看板；亮出 `SHARED` / `PRIVATE` 白名单课题隔离与 `/admin/ops` 生产容器健康（`postgres/redis/storage` 全绿 + 双队列深度 + 动态 SLA 参数字典） |
| **0:45–1:25** | **需求发起方 (`clinician`)** → `/patients`、`/clinical-records` | 建脱敏受试者（顺手演示输入手机号被 `400 PHI_INPUT_REJECTED` 拦截），发起加急「胸部骨骼 3D 打印验证」委托单；展示侧栏按 RBAC 自动隐藏「重建工坊」与「系统治理」 |
| **1:25–2:30** | **重建技师 (`researcher`)** → `/volumes` → `/workbench` → `/batches` | 上传虚构 PHI DICOM Zip 触发**门禁一**（`PENDING_DEID_REVIEW`），展示无明文 `deid_report` 并放行（未放行直连重建返 `409 DEID_REVIEW_REQUIRED`）；在工坊加载 `ct_bone_recon` 预设触发重建（可展示 1 模板 × 多病例批量跑批） |
| **2:30–3:30** | **重建技师 (`researcher`)** → `/runs/:id` → `/clinical-records/:id` | 在 NiiVue 同坐标展示平滑 CT + 离散红膜掩码 + `SPACE=RAS` STL（对照 3D Slicer 截图与 `coronacases_001` 实测 3D Dice `0.9629`）；在委托页生成离线质控预检（`BLOCK`/`WARN`/`PASS`），一键**提审**（门禁二）并演示「载入改参再跑」7/9 节点 `0 ms` 缓存命中 |
| **3:30–4:25** | **质控审阅员 (`reviewer`)** → `/reviews` → `/clinical-records/:id` | 演示技师自审被 SoD 拦截（`409 SOD_VIOLATION`）；审阅员在 NiiVue 拾取 `RAS (x,y,z) mm` 坐标批注、支持打回返工或**签收定稿**，并在病例质控讨论流留痕 |
| **4:25–5:00** | **技师 / 管理员** → `/evaluations`、报告导出、`/admin/audit` | 展示 3D Dice/IoU 双色叠图量化对比与 UTF-8 BOM CSV 汇总导出；一键导出含 Base64 截图、预检与门禁二签核结论的**离线 HTML & Word (`.docx`) 报告**；最后打开审计日志筛选 `EXPORT_*` 台账收尾 |
