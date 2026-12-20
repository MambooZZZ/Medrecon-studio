# MedRecon Studio：医学影像处理与三维重建一体化平台 — 系统架构蓝图（v2.5 · 收敛封版）

> [!IMPORTANT]
> **封版状态**：v2.5 于 2026-12-20 封版，Git 标签 `blueprint-v2.5`。封版后不再进行纯文档交叉评审；变更只能来自**实验或测试证据**（如第 1 周坐标验证、第 2 周预设实测），并须以 ADR（`docs/adr/`）记录“证据 → 决策 → 影响范围”后再修订本文。

> [!NOTE]
> **适用前提**：**个人 + AI 辅助开发、6 周、首次接触医学影像与全栈工程**。
> **核心原则**：“保留能讲清楚的工程亮点，用收窄契约消灭跨组件边界，绝不用堆叠补丁修补极端分支”。文中所有“空间对齐 / 分割有效”类结论均须由第 1 周 Day 1–2 的离线几何实验与黄金测试证实，**未验证前一律视为假设**。

### v2.5 相对 v2.4 的收敛与修正摘要（封版变更）

| 方向 | 具体变更（4 项减法砍边界 + 5 项零增熵修缺陷） |
| :--- | :--- |
| **减法 1：精简调度边界** | **删除 `node_executions.dispatched_at` 字段与“30s `QUEUED` 自动重发”协议**。提交事务后逐节点 `apply_async` 独立捕获异常（Broker 不可达当场置 `FAILED` 并进程内推进终态）；超时对账**仅负责 `RUNNING` 超时判 `FAILED`**，配合落盘前 `FOR UPDATE` 校验 `status == 'RUNNING'` 拦截晚到僵尸 Worker |
| **减法 2：取消状态单源化** | **删除 Redis `cancel:run:{id}` 键**，状态 100% 归口 PostgreSQL（`pipeline_runs.status` 含 `CANCELLING` 过渡态）；Worker `check_cancelled()` 按 2 s 节流主键查询 PG（`< 0.3 ms`），消除 PG ↔ Redis 双写与重启丢状态边界 |
| **减法 3：算子层去 SimpleITK 化** | **DAG 算子层（`operators/`）彻底移除 `SimpleITK`**，100% 统一为 `nibabel + numpy/scipy/skimage + trimesh`（滤波用 `scipy.ndimage`，重采样与预览统一用 `nibabel.processing.resample_from_to`），根除算子间 LPS/RAS 轴序转换与 `qform/sform` 漂移；`SimpleITK/pydicom/pynrrd` 仅限入库转换一步使用 |
| **减法 4：报告同步化与单卷上传契约** | **`POST /runs/{id}/report` 改为 FastAPI 同步生成并返回 `Artifact`**（耗时 `< 100 ms`），砍掉悬空的 `q_default` 报告异步任务；**收窄上传契约为“1 次上传 = 1 个 Volume”**（多序列 DICOM Zip 仅提取切片最多的主 CT 序列）；已被评测引用的 GT 返回 `409` 禁止覆盖，不建产物版本链 |
| **修复：预设、NiiVue 与安全底线** | ① `morph_lcc` 默认 `remove_border_axes="none"`（修复 `[体部掩码]` 触边被整块删空的缺陷），肺部预设移除前置 `hu_clip[-1024, 600]`；② NiiVue 禁用全局 `setInterpolation(true)`，改用 `setColormapLabel` 离散渲染掩码并在切换时清空旧 `meshes`；③ 补齐 `io.py` 确定性写出与 `int16` `rint+clip`、`isotropic_resample` 最小 `spacing` 护栏、Zip 流式解压字节计数、DICOM `file_meta` `(0002,0003)` 同步脱敏与非零负向日期偏移；④ 补齐 `GET /evaluations`、`DELETE /runs/{id}`、`GET /runs/{id}` 的 `run_artifacts` 及第 1 周“先离线几何、后全栈主干”排期 |

---

## 1. 核心架构取舍

| 维度 | v2.5 封版方案 | 放弃了什么 / 原因 | 答辩可讲的工程点 |
| :--- | :--- | :--- | :--- |
| 影像模态 | 一期只做 **CT**（保留 `modality` 字段） | MRI 无统一物理强度刻度，经典阈值方法不适用 | 利用 CT 的 HU 物理刻度获得可解释、稳定的重建基线 |
| 文件存储 | `StorageBackend` 抽象接口 + `LocalVolumeStorage` 共享目录；数据库只存相对 `storage_key` | MinIO 预签名、Host 透传与 CORS 复杂度 | 依赖倒置：新增 `S3Storage` 实现即可替换，天然经过后端鉴权与审计 |
| 异步计算 | Redis + Celery **2 个队列**：`q_default`（仅 `advance_run` 编排推进）/ `q_compute`（入库、算子、评测） | 多队列路由、Celery Beat、Flower、异步报告任务 | 控制面与计算面物理隔离，长耗时算子绝不阻塞调度；支持 `--scale worker_compute=2` 扩容演示 |
| DAG 推进与取消 | PostgreSQL 行锁（`SELECT … FOR UPDATE`）事件驱动推进 + 节点级内容哈希缓存；取消标志直查 PG | 常驻调度器、Redis 取消键、Outbox 补发状态机 | PG 是**唯一状态真源**；重启不丢状态、并行汇聚不重派、改后序参数前序节点秒级命中缓存 |
| 状态同步 | 前端 TanStack Query 对非终态 Run（`QUEUED / RUNNING / CANCELLING`）每 1 s 轮询，终态自动停止 | WebSocket / SSE / Redis Streams | 零丢事件，页面刷新或断网重连后天然恢复 |
| 可视化 | **NiiVue** 一体化 2D/3D 阅片器 + React Flow + `@rjsf/core` | Three.js / GLB 及额外坐标轴翻转 | 体数据、离散标签掩码、二进制 STL 网格在同一 **RAS+ 毫米世界坐标系**下零转换重合 |
| 算法与几何库 | **算子层纯 `nibabel` + `scipy` + `scikit-image` + `trimesh` + `fast-simplification`**（入库层辅以 `pydicom / pynrrd / SimpleITK`） | VTK、WeasyPrint、算子层混用 SimpleITK | 算子层单一坐标与数组约定 `(i, j, k)`，所有 `.nii.gz` 统一确定性写出 |
| 数据模型 | **8 张核心表**（软删除，不做物理 GC） | `projects`、`annotations`、`onnx_models`、产物版本链 | 表职责正交清晰，每张表与每个索引在答辩时均可自洽解释 |

---

## 2. 总体系统架构图

```mermaid
flowchart TD
    subgraph Client["前端工作台 (React + TypeScript + Vite + TanStack Query)"]
        UI_DATA["病例与公开 CT 数据中心"]
        UI_DAG["DAG 编排器 (React Flow + rjsf 参数表单)"]
        UI_VIEWER["NiiVue 2D/3D 阅片器 (MPR / 离散掩码叠加 / STL 网格 / 剖切 / 截图)"]
        UI_EVAL["血缘视图 / 实验对比 / 离线 HTML 报告 / 审计与用户管理"]
    end

    subgraph CoreAPI["FastAPI 后端 (分层: api / services / models)"]
        AUTH["JWT 认证 (查库核验 is_active) + RBAC + 审计 + 用户管理"]
        INGEST["流式上传校验 + 隔离区落盘 + 投递入库任务"]
        DAGAPI["DAG 校验 / 模板 / Run 触发、取消、重跑 / 血缘 / 同步报告生成"]
        FILES["鉴权文件流式下载 (Bearer 校验 + 关键产物审计)"]
        STORAGE_IF["StorageBackend (LocalVolumeStorage)"]
    end

    subgraph AsyncLayer["异步层 (Redis Broker + Celery)"]
        Q_DEF["q_default: advance_run (控制面推进)"]
        Q_COMP["q_compute: 入库脱敏转换 / 影像算子 / 对比评测"]
        THROTTLE["Redis 节流键 (reconcile:throttle:{run_id}, EX 30s)"]
    end

    subgraph Workers["容器化 Worker (非 root 运行)"]
        W_DEF["Default Worker (并发 2~4)"]
        W_COMP["Compute Worker (并发 1, 支持 --scale 横向扩容)"]
        KERNEL["medrecon-engine 算子内核 (纯 nibabel/scipy/skimage/trimesh, 零 Web/DB 依赖)"]
    end

    subgraph Persistence["持久化层"]
        PG["PostgreSQL (8 张表, 唯一状态与取消真源)"]
        VOL["共享存储目录 STORAGE_ROOT (.tmp / quarantine / volumes / runs / reports)"]
    end

    Client -->|"REST + 非终态 Run 1s 轮询"| CoreAPI
    CoreAPI --> PG
    CoreAPI --> STORAGE_IF
    STORAGE_IF --> VOL
    CoreAPI -->|"投递任务 / 对账节流"| AsyncLayer
    Q_DEF --> W_DEF
    Q_COMP --> W_COMP
    W_COMP --> KERNEL
    Workers -->|"状态流转 / 2s 节流查取消与写进度"| PG
    Workers --> VOL
```

---

## 3. 端到端时序图（一次流水线运行与报告导出）

```mermaid
sequenceDiagram
    actor U as 研究员 (浏览器)
    participant API as FastAPI
    participant PG as PostgreSQL
    participant R as Redis
    participant WD as Default Worker
    participant WC as Compute Worker
    participant FS as 共享存储

    U->>API: POST /api/v1/runs (volume_id + DAG)
    API->>API: 唯一源节点 / 无环 / 端口类型 / Pydantic 参数校验
    API->>PG: 插入 pipeline_run (QUEUED) 与全部 node_executions (PENDING)
    API->>R: 投递 advance_run(run_id) 到 q_default
    API-->>U: 202 Accepted + run_id

    WD->>PG: 事务内 FOR UPDATE 锁住 run, 解析就绪节点与 input_artifact_ids
    alt 内容哈希缓存命中 (且产物与预览文件均存在)
        WD->>PG: 节点 SUCCEEDED (cache_hit=true, progress=1.0), 克隆逻辑 artifacts 与指标
    else 未命中
        WD->>PG: 节点 QUEUED, 提交事务
        WD->>R: 逐节点 apply_async(node_exec.id) 到 q_compute (若投递异常则当场标 FAILED 并推进)
    end

    WC->>PG: 事务内锁行校验 status==QUEUED 且 run 未取消 -> 改为 RUNNING
    WC->>FS: 读取输入产物
    WC->>WC: 执行算子 (每 2s 节流查 PG 取消状态与回写进度)
    WC->>FS: 写 work_dir 临时文件 (体数据/掩码同步生成预览)
    WC->>PG: 事务内 FOR UPDATE 二次校验 status==RUNNING 且未取消 -> 原子重命名文件、插入 artifacts、置 SUCCEEDED
    WC->>R: finally 投递 advance_run(run_id)

    loop 每 1 秒, 直到 Run 进入 SUCCEEDED / FAILED / CANCELLED
        U->>API: GET /api/v1/runs/{id} (若非终态且抢到 30s Redis 节流键则投递一次 advance_run 对账)
        API-->>U: Run 状态、全部节点进度、节点 artifacts 与 run_artifacts
    end

    U->>API: GET /api/v1/artifacts/{id}/preview 或 /file (Bearer Token)
    API->>PG: 关键导出产物写审计日志 (MESH_STL / REPORT_HTML / DICOM_ZIP)
    API-->>U: 文件流 -> 前端按 artifact.id 缓存转 Blob URL 交 NiiVue 渲染 (await 完成后 revoke)

    U->>API: POST /api/v1/runs/{id}/report (可选传 screenshot_ids / evaluation_ids)
    API->>FS: Jinja2 同步渲染自包含 HTML (截图转 Base64 + 内联 CSS) 并落盘
    API->>PG: 登记 REPORT_HTML artifact
    API-->>U: 201 Created + Report Artifact
```

---

## 4. 核心机制与医学正确性设计

### 4.1 入库、脱敏与公开数据集（“1 次上传 = 1 个 Volume”）

**支持格式**：`.nrrd`（如 3D Slicer `CTChest`）、`.nii/.nii.gz`（Must）；`.zip` 打包的 DICOM 序列（Should）。

**安全流式入库流程（`POST /volumes` → `q_compute` 执行 `ingest_volume`）**：
1. **上传与隔离落盘**：配置 `TMPDIR=${STORAGE_ROOT}/.tmp`（避免大文件先写内存型 `/tmp` 造成双倍跨盘拷贝）；FastAPI 流式写入 `quarantine/{upload_id}/`，限制上传体积 `≤ 512 MB`。Zip 解压时**按实际写出字节流维护累计计数器**（单条目 `≤ 512 MB`、整包累计解压 `≤ 2 GB`、文件总数 `≤ 2000`，防伪造文件头的 Zip Bomb），并对每个目标路径校验 `target.resolve().is_relative_to(quarantine_dir.resolve())`（防 Zip Slip 与符号链接穿越）。
2. **异步解析、脱敏与标准化**：
   - **单卷映射契约**：若上传为 DICOM `.zip` 且内含多个 `SeriesInstanceUID`，**仅自动选取切片数最多的有效轴位 CT 主序列（切片数 ≥ 10）入库为当前 `Volume`**，其余定位像或次序列在 `deid_report.skipped_series` 中记录说明，不自动分裂多条 `volumes` 记录；遇到机架倾斜（Gantry Tilt）或层间距不一致时明确报错（`volumes.status=FAILED` 并写 `error_message`）。脱敏后的主序列打包为 `volumes/{volume_id}/dicom_deid.zip`，登记为 `output_port="deid_dicom", artifact_type="DICOM_ZIP"`（`run_id=NULL`）。
   - **NRRD / NIfTI 头清理**：读取像素与空间几何后，丢弃 NRRD 自定义键值及 NIfTI `descrip / aux_file / intent_name` 等自由文本字段。
   - **匿名编号 `volumes.code`**：由主序列原始 `SeriesInstanceUID`（非 DICOM 则用源文件 `sha256`）的 HMAC 前缀加短随机后缀生成，配合未删除部分唯一索引避免重复导入冲突。
   - **HU 合理性检查**：检查体素分布下限是否接近 `-1000 HU` 或更低；若数值落在 `[0, 255]` 等疑似归一化灰阶区间，标记 `spatial_meta.hu_valid=false` 并在前端醒目警告。
   - **RAS+ 重定向与防溢出 `int16` 落盘**：统一转换为 `nibabel` 对象并调用 `nib.as_closest_canonical` 重定向至 **RAS+**；读取 `float32` 真实 HU 值后，必须先执行 **`np.nan_to_num` → `np.rint` 四舍五入 → `np.clip(arr, -32768, 32767).astype(np.int16)`**（防止金属伪影高值在 `int16` 强转时发生模 65536 整数溢出回绕），再调用统一 `io.save_nifti_deterministic` 写出 `volumes/{volume_id}/raw.nii.gz`。
   - **按轴预览生成与产物登记**：按 §4.2 公式生成 `volumes/{volume_id}/raw.preview.nii.gz`；登记 `output_port="raw", artifact_type="CT_VOLUME_HU"`（`run_id=NULL`）。随同上传（仅限单文件 NRRD/NIfTI）或入库 `READY` 后通过 `POST /volumes/{id}/ground-truth` 绑定的 GT 掩码，校验与 `raw` 物理包围盒重叠后，同样转 RAS+ 并生成最近邻预览，登记为 `output_port="ground_truth", artifact_type="MASK_LABEL"`（若旧 GT 已被评测引用则返回 `409 Conflict` 拒绝覆盖；GT 校验失败直接返回接口错误，绝不污染已 `READY` 的 `volumes.status`）。
3. **清理隔离区**：无论成功或失败，`finally` 中彻底删除 `quarantine/{upload_id}/` 原件。

**DICOM 脱敏规则（参照 PS3.15 基础保密规范，`engine/medrecon_engine/deid/rules.yaml` 驱动）**：

| 动作 | 覆盖范围与边界处理 |
| :--- | :--- |
| `remove` | `PatientBirthDate`、`PatientAddress`、`InstitutionName`、`InstitutionAddress`、`ReferringPhysicianName`、`OperatorsName`、`OtherPatientIDs` 等直接标识标签，调用 `ds.remove_private_tags()` 清除全部私有标签，**并同步清空 `ds.file_meta` 中的 `SourceApplicationEntityTitle` `(0002,0016)` 与私有元信息 `(0002,0100)/(0002,0102)`** |
| `replace` | `PatientName → "ANON"`，重置 `file_meta.ImplementationVersionName` |
| `hash` | `PatientID`（若为空则回退取原始 `StudyInstanceUID`）、`AccessionNumber` → `HMAC-SHA256(DEID_SALT, value)`，匿名患者号写入 `deid_report.patient_anon_id` |
| `shift_date` | `StudyDate` / `SeriesDate` / `AcquisitionDate` / `ContentDate`：偏移天数固定取负向非零值 `-(30 + (HMAC_int mod 335))`（向过去偏移 `30~364` 天，杜绝 `0` 天未偏移与未来日期；同一患者偏移量恒定） |
| `remap_uid` | 一致性重映射 `StudyInstanceUID`、`SeriesInstanceUID`、`SOPInstanceUID`、`FrameOfReferenceUID`，**并强制同步更新 `ds.file_meta.MediaStorageSOPInstanceUID = ds.SOPInstanceUID` `(0002,0003)`**（防止文件头残留原始 UID 或触发阅读器校验报错） |
| `keep` | `PixelSpacing`、`SliceThickness`、`SpacingBetweenSlices`、`ImagePositionPatient`、`ImageOrientationPatient`、`RescaleSlope`、`RescaleIntercept` 等成像几何与 HU 物理标签 |

- `deid_report` 仅记录规则动作统计、跳过序列说明与匿名 ID，**严禁出现任何原始 PHI 明文**；对 `BurnedInAnnotation` 仅输出风险提示并声明“不检测像素内烧录文字”。
- `scripts/make_mock_phi_dicom.py` 生成带虚构姓名、医院 AE Title 与日期的测试 DICOM 序列，供脱敏前后对比与 `dicom_deid.zip` 头字段核验。

**公开数据集（`datasets/manifest.yaml` + `scripts/seed_datasets.py`）**：

| 数据集 | 用途 | 选型与实操约束 |
| :--- | :--- | :--- |
| 3D Slicer `CTChest.nrrd` | 骨骼与肺部三维重建主演示 | NRRD 格式（约 30 MB），无 GT |
| `COVID-19-CT-Seg`（Zenodo 3757476） | 肺部分割与 GT 计算 3D Dice / IoU | **仅选用 `coronacases_001~010` 原图**（保留真实 HU 值，避开 `radiopaedia_*` 的 `0~255` 归一化序列）；**GT 严格选用 `Lung_Mask` 目录**（`1=左肺, 2=右肺`，避开被感染标签 `3` 覆盖的合并掩码）；评测时合并前景 `{1, 2}`；非商业学术许可 |
| 扩展候选（如 MSD 子集） | 可选扩展 | 支持 `--from-local-archive` 从本地归档抽取单病例，避免 CI 或现场拉取 GB 级整包 |

---

### 4.2 坐标系统、确定性 I/O 与几何约定（质量红线）

1. **唯一世界坐标与单一算子库约定**：
   - 所有持久化的体数据、掩码、网格统一采用 **RAS+ 毫米世界坐标**。
   - **DAG 算子层（`medrecon_engine/operators/`）禁止引入 `SimpleITK`**：所有体数据在内存中统一为 `nibabel` 的 `(i, j, k)` 数组（**RAS+ 下第 2 轴 `arr[:, :, k]` 为轴位 Axial 切片**）与 `4×4` `img.affine`，从根源上消除 LPS/RAS 与 `(z, y, x)` 轴序混用。
   - **内存与类型控制**：`io.py` 读取体数据统一使用 `int16` 或 `np.asarray(img.dataobj, dtype=np.float32)` / `img.get_fdata(dtype=np.float32)`，严禁裸调默认 `float64` 的 `get_fdata()`；`MASK_LABEL` 统一为 `uint8`。
2. **统一确定性 NIfTI 写出（`io.save_nifti_deterministic`）**：
   - 所有 `.nii.gz`（含入库 `raw`、预览图及全部算子输出）必须经此唯一出口落盘：构造**全新** `nib.Nifti1Image(data, affine)`（不拷贝旧 header 防止残留斜率或脏文本），显式执行 `img.header.set_slope_inter(1.0, 0.0)`，同步设置 `img.set_sform(affine, code=1)` 与 `img.set_qform(affine, code=1)`，并通过 `nibabel._compression.DeterministicGzipFile(path, mode="wb", mtime=0)` 写出，确保相同逻辑内容的 `sha256` 跨运行 100% 恒定。
3. **网格生成、平滑与抽稀导出**（`reconstruct.marching_cubes` / `mesh.smooth` / `mesh.decimate_and_export`）：
   - **空掩码与雪花噪声保护**：`if not np.any(mask)` 抛出业务异常 `EMPTY_MASK`（“分割结果为空，请调整阈值或过滤参数”）；掩码四周补 1 体素的 `0` 闭合边界；调用 `skimage.measure.marching_cubes(padded_mask, level=0.5)` **不传 `spacing`**，若生成三角面数 `> 5,000,000`（典型如未去噪误设阈值产生的雪花掩码）提前抛出 `MESH_TOO_DENSE` 引导先去噪或调大体积过滤，防止后续内存耗尽；
   - **仿射变换与法线校正**：输出顶点减去补边偏移 `1` 后左乘 `4×4` `nibabel` `affine` 得到 RAS+ 毫米坐标；若 `np.linalg.det(affine[:3, :3]) < 0`，调用 `mesh.invert()` 翻转绕序使法线朝外、体积为正；在 `marching_cubes` 产物 `metadata` 中即记录初始水密体积；
   - **平滑与安全抽稀**：`mesh.smooth` 采用 `trimesh` Taubin 平滑并清理退化面片；`mesh.decimate_and_export` **先计算抽稀前水密体积 `pre_decimation_volume_cm3`**，随后若 `len(mesh.faces) > max_faces`（默认 `300,000`）或指定了抽稀比例，将顶点显式转为 `np.float32`、面转为 `np.int32` 传入 `fast_simplification.simplify`（若原面数已 `≤ max_faces` 且未要求额外抽稀则直接跳过，防负削减比报错）；同时记录 `face_count_before/after`、`is_watertight`、`volume_cm3`（抽稀后仍水密时填写，否则参考 `pre_decimation_volume_cm3`）与 `surface_area_cm2`（单位换算：`mm³ / 1000 → cm³`，`mm² / 100 → cm²`）；
   - **二进制 STL `SPACE=RAS` 80 字节头**：导出二进制 STL 时用 `b"MedRecon binary STL SPACE=RAS".ljust(80, b"\x00")[:80]` 替换前 80 字节文件头（**严禁以 `solid` 开头**），确保 3D Slicer（`vtkMRMLModelStorageNode`）自动按 RAS 解析不翻转 X/Y，且与 NiiVue 直接对齐。
4. **按轴独立降采样预览网格（与原图严格共享物理包围盒与中心点）**：
   - 针对每个 `Volume` 的 `raw` 网格 `(old_shape, old_affine)` 计算该病例统一的预览目标网格 `(new_shape, new_affine)`：
     - `new_shape_i = min(old_shape_i, 256)`（保护厚层 CT 如 `512×512×80` 的 Z 轴不被砍半）
     - `scale_i = old_shape_i / new_shape_i`（记向量 `scale = [scale_0, scale_1, scale_2]`）
     - `new_affine[:3, :3] = old_affine[:3, :3] @ np.diag(scale)`
     - `new_affine[:3, 3] = old_affine[:3, 3] + 0.5 * (old_affine[:3, :3] @ (scale - 1))`
   - 预览重采样与跨网格对齐统一调用 `nibabel.processing.resample_from_to`：`CT_VOLUME_HU`（含 `raw` 与预处理中间体数据）用 `order=1, cval=-1024`（线性插值，空气填充），`MASK_LABEL` 用 `order=0, cval=0`（最近邻插值，零背景填充）。
5. **第 1 周 Day 1–2 离线几何验证实验与黄金测试（最高优先级门禁）**：
   - **离线实验**（`scripts/spike_coords.py`）：不启动数据库与 Celery，直接读取 `CTChest.nrrd` 完成 RAS+ 落盘、按轴预览、阈值分割与带 `SPACE=RAS` 头的二进制 STL 导出，分别拖入 **3D Slicer** 与极简静态 **NiiVue** 页面，截图存档确认三者方向、位置与体积完全一致，写入 `docs/adr/002-ras-coordinates.md`。
   - **黄金几何测试**（`engine/tests/test_geometry_golden.py`）：半径 `20 mm` 球体在各向同性、非各向同性 spacing（如 `0.7×0.7×2.5 mm`）、**负行列式翻转 affine** 三种条件下重建网格水密且体积误差 `< 2%`；预览网格与原网格物理中心偏差 `< 1e-4 mm`；全零掩码稳定抛出 `EMPTY_MASK`。

---

### 4.3 插件化算子内核（`medrecon-engine`）与 DAG JSON 契约

```python
class ArtifactType(StrEnum):
    CT_VOLUME_HU = "CT_VOLUME_HU"     # 体素值为 HU 的 CT 体数据 (.nii.gz, int16/float32)
    MASK_LABEL = "MASK_LABEL"         # 标签掩码 (.nii.gz, uint8)
    MESH_STL = "MESH_STL"             # 二进制 STL (RAS+ mm, 80B 头含 SPACE=RAS)
    METRICS_JSON = "METRICS_JSON"
    SCREENSHOT_PNG = "SCREENSHOT_PNG"
    REPORT_HTML = "REPORT_HTML"
    DICOM_ZIP = "DICOM_ZIP"           # 脱敏后可导出的主序列 DICOM 压缩包

class BaseOperator(ABC):
    operator_id: str                          # 如 "segment.threshold_hu"
    version: str                              # 语义版本, 算法行为改变必须升级
    input_spec: dict[str, ArtifactType]       # {"volume": ArtifactType.CT_VOLUME_HU}
    output_spec: dict[str, ArtifactType]      # {"mask": ArtifactType.MASK_LABEL}
    params_schema: type[BaseModel]            # 导出 JSON Schema 驱动前端 @rjsf/core
    timeout_s: int = 600

    @abstractmethod
    def run(self, inputs: dict[str, Path], params: BaseModel, ctx: ExecutionContext) -> dict[str, Path]: ...

class ExecutionContext(Protocol):
    work_dir: Path                            # 节点私有临时目录
    def report_progress(self, fraction: float, message: str = "") -> None: ...  # 内部至少间隔 2s 写 PG
    def check_cancelled(self) -> None: ...    # 内部至少间隔 2s 查 PG run.status, 取消时抛 OperationCancelled
    logger: logging.Logger
```

**`dag_definition` / `dag_snapshot` JSON 契约**（前后端共用，由 `dag_compiler.py` 严格校验）：

```json
{
  "nodes": [
    { "id": "input_raw", "type": "volume_source", "position": { "x": 0, "y": 100 } },
    { "id": "denoise_1", "type": "operator", "operator_id": "preprocess.denoise", "params": { "method": "median", "radius": 1 }, "position": { "x": 240, "y": 100 } }
  ],
  "edges": [
    { "source_node": "input_raw", "source_port": "volume", "target_node": "denoise_1", "target_port": "volume" }
  ]
}
```

- **编译校验规则**：① 必须包含且仅包含 1 个 `type="volume_source"` 源节点（固定输出端口 `volume: CT_VOLUME_HU`，运行时自动绑定目标病例的 `output_port="raw"` artifact，不生成 `node_executions` 行）；② 无环（Kahn 拓扑排序）；③ 每条边的上下游端口存在且 `ArtifactType` 严格一致；④ 每个算子节点的全部 `input_spec` 端口有且仅有 1 条入边；⑤ `params` 经对应算子 `params_schema` 校验并补全默认值。
- **独立 CLI 可执行**：`python -m medrecon_engine run dag.json --input ct.nii.gz --out-dir ./out`（零 Web/DB/Redis 依赖）。
- 每个 `MASK_LABEL` 落盘时自动计算 `foreground_voxels` 与 `mask_volume_cm3`（`voxels * abs(det(affine[:3, :3])) / 1000`）写入 `artifacts.metadata`。

| 阶段 | 算子 ID | 输入 → 输出 | 实现要点（纯 `nibabel + scipy/skimage + trimesh`） | 优先级 |
| :--- | :--- | :--- | :--- | :---: |
| 预处理 | `preprocess.hu_clip` | `volume` → `volume` | 将 HU 截断至 `[min_hu, max_hu]`，**不归一化**；显示窗宽窗位仅在前端 NiiVue 调节 | Must |
| 预处理 | `preprocess.denoise` | `volume` → `volume` | `scipy.ndimage` 高斯滤波（按 `sigma_mm / spacing_mm` 换算各轴 `sigma`）或中值滤波（`size=2*radius+1`），原样保留 `affine` | Must |
| 预处理 | `preprocess.isotropic_resample` | `volume` → `volume` | 基于 `nibabel` 矩阵构造目标各向同性网格并 `resample_from_to(order=1, cval=-1024)`；**强制限制 `target_spacing_mm >= 0.5` 且预估输出体素总数 `≤ 2.5e8`**（防 OOM） | Must |
| 分割 | `segment.threshold_hu` | `volume` → `mask` | HU 闭区间 `[lower_hu, upper_hu]` 阈值化；可选 Otsu 自适应阈值 | Must |
| 分割 | `segment.mask_logic` | `mask_a`, `mask_b` → `mask` | `AND` / `OR` / `SUB`（`A - B`）；若两输入 `shape` 或 `affine`（`atol=1e-3`）不一致，先将 `mask_b` 最近邻重采样到 `mask_a` 网格 | Must |
| 分割 | `segment.morph_lcc` | `mask` → `mask` | 固定顺序：`remove_border_axes`（**默认 `"none"`**，可选 `"xy"` 仅去接触四侧面的连通域 / `"xyz"`）→ `min_volume_mm3`（物理体积过滤）→ `top_k` → 3D 闭运算（`closing_radius`）→ 逐层轴位（第 2 轴）2D 填洞（`fill_holes_2d`） | Must |
| 重建 | `reconstruct.marching_cubes` | `mask` → `mesh` | 空掩码与超密面数保护 + 补边 + `nibabel` affine 变换 + 负行列式翻转 + `SPACE=RAS` 二进制 STL | Must |
| 后处理 | `mesh.smooth` | `mesh` → `mesh` | `trimesh` Taubin 无收缩平滑 + 清理退化面片 | Must |
| 导出 | `mesh.decimate_and_export` | `mesh` → `mesh` + `metrics` | 先算 `pre_decimation_volume_cm3`，超 `max_faces`（默认 300k）时以 `float32/int32` 调 `fast-simplification` 抽稀，导出 `SPACE=RAS` 二进制 STL 与 `metrics.json` | Must |
| 分割 | `segment.region_growing` | `volume` → `mask` | 种子点为 RAS 毫米坐标（从 NiiVue 十字线拾取），经 `inv(affine)` 换算体素索引后做 3D 连通区间生长 | Could |
| 分割 | `segment.onnx_infer` | `volume` → `mask` | 仅预留插件接口与模型卡 JSON 契约规范 | Could |

**内置 2 套预设 DAG 模板（均含真实分支与 `mask_logic` 汇合拓扑）**：

```text
1) CT 骨骼重建:
   input_raw → denoise(median, r=1)
     ┬→ threshold_hu[lower=300]                                                                          ─┐
     └→ threshold_hu[lower=-500] → morph_lcc(remove_border_axes="none", top_k=1, closing=2, fill_2d=true) ─┴→ mask_logic(AND)
   → morph_lcc(remove_border_axes="none", min_volume_mm3=500, closing=1)
   → marching_cubes → smooth → decimate_and_export

2) CT 肺部重建:
   input_raw
     ┬→ threshold_hu[lower=-1050, upper=-400]                                                             ─┐
     └→ threshold_hu[lower=-500] → morph_lcc(remove_border_axes="none", top_k=1, closing=2, fill_2d=true) ─┴→ mask_logic(AND)
   → morph_lcc(remove_border_axes="xy", min_volume_mm3=5000, top_k=2, closing=2, fill_2d=true)
   → marching_cubes → smooth → decimate_and_export
```

> [!WARNING]
> **已知经典算法局限（写入文档并在答辩时主动阐述）**：骨骼阈值会把造影增强的大血管/钙化斑块一并检出；肺部阈值结果天然包含气管与主支气管，且当左右肺经气管连为单一连通域时，若扫描下界包含较大胃泡（腹腔气体），`top_k=2` 可能将其纳入（第 2 周用 `CTChest` 与 `coronacases` 实测核验后再决定是否微调预设参数）；这些是经典无监督阈值分割的物理边界而非系统缺陷。

---

### 4.4 持久化 DAG 调度、单源取消、内容缓存与容错

**推进算法（`advance_run`，运行在 `q_default`）**：

```python
def advance_run(run_id: UUID) -> None:
    to_dispatch: list[UUID] = []  # 存放 node_executions.id (UUID 主键)
    with db.begin():
        run = select(PipelineRun).where(PipelineRun.id == run_id).with_for_update().one()
        if run.status in ("SUCCEEDED", "FAILED", "CANCELLED"):
            return
        reconcile_running_timeouts(run)
        # 仅检查: status == "RUNNING" 且 now() - started_at > timeout_s + 60s
        #   → 置为 FAILED ("Execution timed out or worker lost"), finished_at = now()
        if run.status == "CANCELLING":
            mark_nodes(run, states=("PENDING", "QUEUED"), target="CANCELLED")
        else:
            changed = True
            while changed:                            # 不动点迭代: 缓存命中会立即解锁下游节点
                changed = propagate_skipped(run)      # 上游 FAILED/CANCELLED/SKIPPED → 下游 PENDING 置 SKIPPED
                for node in ready_nodes(run):         # 全部上游均 SUCCEEDED 的 PENDING 节点
                    node.input_artifact_ids = resolve_input_artifacts(run, node)
                    node.cache_key = compute_cache_key(node)
                    hit = find_valid_cache(node.cache_key)  # 仅检索未软删除的 Run 与 Volume
                    if hit and artifact_and_preview_files_exist(hit):
                        clone_logical_artifacts(hit, node)
                        node.status = "SUCCEEDED"
                        node.cache_hit = True
                        node.cache_source_node_id = hit.cache_source_node_id or hit.id
                        node.metrics = {**(hit.metrics or {}), "duration_ms": 0}
                        node.progress = 1.0
                        node.started_at = node.finished_at = now()
                        changed = True
                    else:
                        node.status = "QUEUED"
                        node.queued_at = now()
                        to_dispatch.append(node.id)
        if run.status == "CANCELLING":
            propagate_skipped(run)
        update_run_status_and_progress(run)           # 首个节点启动写 started_at; 全部节点终态后收敛 Run 终态

    # 事务提交后再向 Redis 投递任务, 单节点隔离异常
    dispatch_failed = False
    for node_exec_id in to_dispatch:
        try:
            execute_node.apply_async(args=[str(node_exec_id)], queue="q_compute", task_id=f"node-{node_exec_id}")
        except Exception as exc:
            mark_node_failed(node_exec_id, f"Broker dispatch error: {exc}")
            dispatch_failed = True
    if dispatch_failed:
        advance_run(run_id)                           # 进程内直接收敛下游 SKIPPED 与 Run 状态
```

**Worker 执行规范（`execute_node(node_exec_id)`，运行在 `q_compute`）**：
1. **幂等认领**：事务内 `FOR UPDATE` 锁住 `node_execution`（及所属 `run` 状态）——若 `node.status != "QUEUED"` 或 `run.status in ("CANCELLING", "CANCELLED")`，若属取消则顺带置 `CANCELLED`，随后直接返回；否则置为 `RUNNING`、`started_at = now()`。
2. **隔离计算**：在私有 `work_dir` 内执行算子；算子间调用 `ctx.check_cancelled()`（每 2 s 节流查一次 PG `run.status`）与 `ctx.report_progress()`；对 `CT_VOLUME_HU` 和 `MASK_LABEL` 产物同步在临时目录生成对应 `Volume` 预览网格的预览文件。
3. **二次锁校验提交（防僵尸覆盖）**：算子返回后，事务内再次 `SELECT ... FOR UPDATE` 锁住 `node_execution` 并核对 `run.status`：**仅当 `node.status == "RUNNING"` 且 `run.status not in ("CANCELLING", "CANCELLED")` 时**，才将临时文件原子重命名至 `runs/{run_id}/{node_id}/{port}.{ext}`、插入 `artifacts` 记录并置 `SUCCEEDED`（`progress=1.0, finished_at=now()`）；若已被超时对账器判为 `FAILED` 或用户已触发取消，则清理临时目录放弃覆盖（取消场景置 `CANCELLED`）。捕获 `OperationCancelled` 置 `CANCELLED`，其余异常置 `FAILED` 并写入可读 `error_message`。
4. **驱动推进**：`finally` 中清理 `work_dir` 并向 `q_default` 投递 `advance_run(run_id)`。

**节点与 Run 状态机**（状态单向演进，重试通过同快照新建 Run 实现）：

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> SKIPPED: 上游失败、取消或跳过
    PENDING --> CANCELLED: 用户取消
    PENDING --> SUCCEEDED: 缓存命中 (cache_hit=true)
    PENDING --> QUEUED: 依赖就绪且未命中缓存
    QUEUED --> RUNNING: Worker 认领
    QUEUED --> CANCELLED: 用户取消
    QUEUED --> FAILED: Broker 投递异常
    RUNNING --> SUCCEEDED: 二次锁校验通过并落盘
    RUNNING --> FAILED: 算子异常、超时或 Worker 丢失对账
    RUNNING --> CANCELLED: 协作式取消
    SUCCEEDED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
    SKIPPED --> [*]
```

- **Run 状态收敛规则**：初始 `QUEUED` → 有节点开始执行变 `RUNNING` → 用户点击取消时：若无活跃 `RUNNING` 节点则直接变 `CANCELLED`，若仍有 `RUNNING` 节点则变 `CANCELLING`（前端继续 1 s 轮询并展示“取消中”），待全部节点进入终态后收敛（全 `SUCCEEDED` 为 `SUCCEEDED`；含 `CANCELLED` 或处于 `CANCELLING` 为 `CANCELLED`；其余为 `FAILED`）。`progress` = 已终态节点数 / 总算子节点数。
- **重跑（重试即重跑）**：`POST /runs/{id}/rerun` 复制原 `dag_snapshot` 新建 `PipelineRun`（`parent_run_id` 指向原 Run），已成功的前序节点自动命中内容缓存，仅重算失败分支及其下游。
- **无 Beat 超时对账触发点**：① 每次 `advance_run`；② FastAPI 启动 lifespan 中对所有非终态（`QUEUED / RUNNING / CANCELLING`）Run 各投递一次 `advance_run`；③ `GET /runs/{id}` 发现 Run 非终态时执行 Redis `SET reconcile:throttle:{run_id} 1 NX EX 30`，抢锁成功才投递一次，避免 1 s 轮询放大队列消息。

**内容寻址缓存规则**：
- `cache_key = SHA256(operator_id ‖ operator_version ‖ canonical_json(经 Pydantic 补全默认值的参数) ‖ sorted("port:artifact_sha256"))`。
- 命中条件：存在 `status="SUCCEEDED"` 的历史节点（所属 Run 与 Volume 均 `deleted_at IS NULL`），且其产出的全部 `storage_key` 与非空 `preview_storage_key` 物理文件均存在。
- 命中行为：为当前 Run 新建**逻辑 `artifacts` 记录**（复用只读物理路径）；v1 删除 Volume 与 Run 均为软删除，不做物理文件 GC。算子实现改动影响输出时**必须升级 `BaseOperator.version`**（写入 `AGENTS.md` 硬性红线）。

**Celery 关键配置**：

```python
task_acks_late = True
task_reject_on_worker_lost = False                       # Worker 崩溃不盲目重投, 由 RUNNING 超时对账兜底
worker_prefetch_multiplier = 1                           # 禁止长任务预取囤积, 保证 --scale 均匀负载
broker_transport_options = {"visibility_timeout": 1800}  # 大于最长单节点硬超时, 幂等状态锁兜底
task_soft_time_limit = 600
task_time_limit = 660                                    # Linux 容器内强制回收卡死子进程
worker_max_tasks_per_child = 20                          # 定期轮换子进程释放大数组内存池
task_ignore_result = True                                # 禁用 result backend, PG 为唯一状态真源
task_routes = {"app.workers.tasks_orchestrate.advance_run": {"queue": "q_default"}}
task_default_queue = "q_compute"
```

Compute Worker 启动参数固定 `-c 1`，容器环境变量限制内部多线程避免 CPU 争抢：`OMP_NUM_THREADS=2`、`OPENBLAS_NUM_THREADS=2`、`MKL_NUM_THREADS=2`。

---

### 4.5 文件访问、鉴权、审计与前端 NiiVue 规范

- **统一鉴权流式下载**：所有产物均通过 `GET /api/v1/artifacts/{id}/file` 与 `GET /api/v1/artifacts/{id}/preview`（携带 `Authorization: Bearer`）由 FastAPI `FileResponse` 返回；下载 `MESH_STL`、`REPORT_HTML`、`DICOM_ZIP` 时自动写入 `audit_logs`（高频预览请求不审计）。
- **前端 NiiVue 阅片器规范（防锯齿、防残留、防轮询重拉）**：
  1. **Blob 生命周期**：`fetch` 获取 Blob → `URL.createObjectURL` → `await nv.loadVolumes([{ url, name: "preview.nii.gz" }])` / `await nv.loadMeshes([{ url, name: "model.stl" }])`（`name` 必须带扩展名供加载器识别格式）→ **`await` 完成后再调用 `URL.revokeObjectURL`**；
  2. **平滑背景 CT + 离散掩码配色**：**保持全局 `nv.setInterpolation(false)`**（确保降采样至 `256` 的背景灰阶 CT 保持平滑三线性插值，绝不出现方块马赛克），对叠加的掩码图层调用 **`nv.setColormapLabel(overlayIndex, discreteLabelCmap)`**（`0` 透明度为 `0`，各前景标签映射离散纯色）；
  3. **单实例图层协调**：全局或页面级复用同一个 `<canvas>` / `Niivue` 实例（避免超出浏览器 WebGL 上下文上限）；切换病例或切换到无网格算子节点时，统一经 `syncViewerLayers` 协调，**无网格时必须显式执行 `await nv.loadMeshes([])`** 清除旧 3D 模型残留；截图导出前先调用 `nv.drawScene()`（或初始化开启 `preserveDrawingBuffer: true`）；
  4. **轮询解耦**：阅片器加载 Effect / Query **仅依赖当前选中的不可变 `artifact.id`**，严禁将每 1 s 刷新引用的 `run` 整个对象作为依赖导致重复下载。
- **认证与账号即时吊销**：密码哈希采用 Argon2id；Access Token 有效期 8 h（存内存与 `sessionStorage`，v1 不做 Refresh Token）；**`get_current_user` 每次请求按 JWT `sub` 主键查库核验 `user.is_active == True` 并以数据库最新 `user.role` 为准**（确保管理员停用或降权即时生效）；提供 `scripts/seed_users.py` 初始化默认 `ADMIN` 与演示账号。

**RBAC 权限矩阵**：

| 操作 | ADMIN | RESEARCHER | REVIEWER |
| :--- | :---: | :---: | :---: |
| 查看病例 / Run / 血缘 / 三维模型 / 评测与报告 | ✅ | ✅（实验室内共享可见） | ✅ |
| 上传病例与 GT、创建模板、触发/取消/重跑 Run、发起对比、导出报告与脱敏 DICOM | ✅ | ✅ | ❌ |
| 软删除 Volume 或 Run（存在非终态关联 Run 时返 `409`） | ✅ | 仅限本人创建 | ❌ |
| 用户管理（创建/启停/改角色）、查看全局审计日志 | ✅ | ❌ | ❌ |

---

### 4.6 实验对比与同步自包含离线 HTML 报告

- **异步评测对比（`POST /evaluations` → `q_compute`）**：
  - 校验 `baseline_artifact_id` 与 `candidate_artifact_id` 归属同一 `volume_id` 且同为 `MASK_LABEL`（含 `ground_truth`）或同为 `MESH_STL`，不匹配返回 `400`。
  - **掩码 vs 掩码**：支持 `params: { "baseline_labels": [1, 2], "candidate_labels": [1] }`（不传默认各自将 `> 0` 合并为二值前景，天然适配 `coronacases` 左右肺标签 `{1, 2}` 与阈值掩码 `{1}` 的对比）；若网格不同，先将候选掩码 `resample_from_to(order=0, cval=0)` 对齐至基准网格，计算 **3D Dice、IoU、双方物理体积与体积差（cm³）**。
  - **网格 vs 网格**：对比体积差（优先取各自水密体积）、表面积差与三角面数（HD95 / Chamfer 列为 Could）。
- **同步离线 HTML 报告（`POST /runs/{id}/report`，FastAPI 内直接完成）**：
  - 接收可选 `{ "evaluation_ids": [...], "screenshot_ids": [...] }`（缺省自动收集当前 Run 关联的已完成对比与该 Run 下全部 `SCREENSHOT_PNG`）；
  - `report_builder` 使用 Jinja2 渲染脱敏摘要、DAG 拓扑与参数快照表、各节点耗时与缓存命中标记、核心几何指标、对比评测表，并将截图编码为 **Base64 Data URI** 配合**全内联 CSS** 写出单一 `.html` 文件，登记为 `REPORT_HTML` artifact（`source_node_execution_id=NULL`）后同步返回 `201 Created`；下载后可在任意无网电脑独立打开不裂图，并支持浏览器一键打印为 PDF。

---

## 5. 8 张核心表（PostgreSQL ER 图）

```mermaid
erDiagram
    users ||--o{ volumes : uploads
    users ||--o{ pipeline_templates : authors
    users ||--o{ pipeline_runs : triggers
    users ||--o{ audit_logs : generates
    volumes ||--o{ artifacts : owns
    volumes ||--o{ pipeline_runs : targets
    pipeline_templates ||--o{ pipeline_runs : instantiates
    pipeline_runs ||--o{ pipeline_runs : rerun_of
    pipeline_runs ||--o{ node_executions : contains
    node_executions ||--o{ artifacts : produces
    artifacts ||--o{ evaluation_comparisons : compared

    users {
        uuid id PK
        string username UK
        string password_hash "Argon2id"
        string role "ADMIN | RESEARCHER | REVIEWER"
        boolean is_active
        timestamp created_at
    }

    volumes {
        uuid id PK
        string code "匿名序列编号, 未软删部分唯一"
        string modality "CT"
        string source_format "DICOM | NRRD | NIFTI"
        string dataset_source "manifest id 或 upload"
        string status "INGESTING | READY | FAILED"
        jsonb spatial_meta "shape, spacing_mm, affine_4x4, hu_valid"
        jsonb deid_report "含 patient_anon_id, skipped_series 与动作统计"
        text error_message "入库失败原因, 可空"
        uuid created_by FK "系统种子导入时可空"
        timestamp created_at
        timestamp deleted_at "软删除"
    }

    pipeline_templates {
        uuid id PK
        string template_key "与 version 组成唯一键"
        int version "发布后不可变"
        string name
        boolean is_preset
        jsonb dag_definition
        uuid created_by FK "预置模板可空"
        timestamp created_at
    }

    pipeline_runs {
        uuid id PK
        uuid template_id FK "临时运行可空"
        uuid volume_id FK
        uuid parent_run_id FK "重跑来源, 可空"
        string status "QUEUED | RUNNING | CANCELLING | SUCCEEDED | FAILED | CANCELLED"
        jsonb dag_snapshot
        float progress
        uuid triggered_by FK
        timestamp created_at
        timestamp started_at "首个节点启动时写入, 可空"
        timestamp finished_at
        timestamp deleted_at "软删除"
    }

    node_executions {
        uuid id PK
        uuid run_id FK "与 node_id 组成唯一键"
        string node_id
        string operator_id
        string operator_version
        string queue_name
        string status "PENDING | QUEUED | RUNNING | SUCCEEDED | FAILED | CANCELLED | SKIPPED"
        jsonb params "经 Pydantic 补全默认值后的规范化参数"
        jsonb input_artifact_ids "输入端口到 artifact id 的映射"
        string cache_key "普通索引"
        boolean cache_hit
        uuid cache_source_node_id "根计算来源节点 id, 可空"
        float progress
        jsonb metrics "duration_ms 与算子指标"
        text error_message
        timestamp queued_at
        timestamp started_at
        timestamp finished_at
    }

    artifacts {
        uuid id PK
        uuid volume_id FK
        uuid run_id FK "入库产物为空"
        uuid source_node_execution_id FK "入库产物、截图与报告为空"
        string output_port "raw | ground_truth | deid_dicom | volume | mask | mesh | metrics | screenshot | report"
        string artifact_type "CT_VOLUME_HU | MASK_LABEL | MESH_STL | METRICS_JSON | SCREENSHOT_PNG | REPORT_HTML | DICOM_ZIP"
        string storage_key "相对 STORAGE_ROOT 的路径"
        string preview_storage_key "体数据与掩码的降采样预览路径, 可空"
        string sha256
        bigint size_bytes
        jsonb metadata "mask_volume_cm3 / pre_decimation_volume_cm3 / mesh stats"
        timestamp created_at
    }

    evaluation_comparisons {
        uuid id PK
        uuid volume_id FK "冗余归属便于按病例列表筛选"
        string name
        uuid baseline_artifact_id FK
        uuid candidate_artifact_id FK
        jsonb params "baseline_labels / candidate_labels"
        string status "QUEUED | RUNNING | SUCCEEDED | FAILED"
        jsonb metrics "dice, iou, volume_diff_cm3, area_diff_cm2"
        text error_message "失败原因, 可空"
        uuid created_by FK
        timestamp created_at
        timestamp finished_at
    }

    audit_logs {
        bigint id PK
        uuid user_id FK "登录失败时可空"
        string action
        string resource_type
        string resource_id
        jsonb detail
        string ip_address
        timestamp created_at
    }
```

**关键索引与完整性约束**：
- `volumes`：部分唯一索引 `UNIQUE (code) WHERE deleted_at IS NULL`；
- `artifacts`：部分唯一索引 `UNIQUE (volume_id, output_port) WHERE run_id IS NULL`（保证每个病例至多一份 `raw`、`ground_truth`、`deid_dicom`；GT 已被 `evaluation_comparisons` 外键引用时拒绝替换）；
- `pipeline_templates`：唯一约束 `(template_key, version)`；
- `node_executions`：唯一约束 `(run_id, node_id)`，普通索引 `(cache_key)`；
- **血缘图组装**：无需在 PostgreSQL 中对 JSONB 编写递归 SQL，后端按 `run_id` 一次性查出 `node_executions`、`artifacts` 及所属 `volume` 的 `raw` artifact（并附带 `cache_source_node_id` 跨 Run 引用信息）在应用层直接组装有向图返回。

---

## 6. 接口清单（统一前缀 `/api/v1`，详细 Schema 由 FastAPI OpenAPI 自动生成）

| 模块 | 端点与核心语义 |
| :--- | :--- |
| 认证与用户 | `POST /auth/login`、`GET /auth/me`、`GET /users`（ADMIN）、`POST /users`（ADMIN）、`PATCH /users/{id}`（ADMIN，启停账号或改角色即时生效） |
| 病例与 GT | `GET /volumes`、`POST /volumes`（multipart，单文件 NRRD/NIfTI 支持可选附带 `gt_file`；Zip 仅单主序列入库）、`POST /volumes/{id}/ground-truth`（绑定或未引用时替换 GT）、`GET /volumes/{id}`、`DELETE /volumes/{id}`（有活跃 Run 时返 `409`） |
| 算子与模板 | `GET /operators`（返回端口规格与 Pydantic JSON Schema）、`GET /templates`、`POST /templates`、`GET /templates/{key}/versions` |
| 流水线运行 | `POST /runs`、`GET /runs?volume_id=`、`GET /runs/{id}`（轮询主接口：返回 Run 状态、全部节点与节点产物，**以及顶层 `run_artifacts` 截图/报告列表**）、`POST /runs/{id}/cancel`、`POST /runs/{id}/rerun`、`DELETE /runs/{id}`（非终态返 `409`）、`GET /runs/{id}/lineage` |
| 产物与截图 | `GET /artifacts/{id}`、`GET /artifacts/{id}/file`（关键产物计审计）、`GET /artifacts/{id}/preview`、`POST /runs/{id}/screenshots` |
| 对比与报告 | `POST /evaluations`、`GET /evaluations?volume_id=`（按病例恢复历史对比列表）、`GET /evaluations/{id}`、`POST /runs/{id}/report`（**同步生成自包含 HTML 并返回 `201`**） |
| 管理与运维 | `GET /audit-logs`（ADMIN）、`GET /healthz`（检查 PG、Redis 与 `STORAGE_ROOT` 可写性） |

统一错误响应：`{"code": "EMPTY_MASK", "message": "分割结果为空，请调整阈值或过滤参数", "detail": {}}`；列表接口统一采用 `?page=1&size=20` 分页。

---

## 7. 目录结构与开发部署环境

```text
medrecon-studio/
├── AGENTS.md                         # AI 协作红线: 算子层禁 SimpleITK、RAS+ 与确定性写出、算子改行为必升 version
├── .gitattributes                    # *.sh / Dockerfile 强制 LF
├── .env.example                      # DATABASE_URL, REDIS_URL, STORAGE_ROOT, JWT_SECRET, DEID_SALT, INIT_ADMIN_*, HOST_UID, HOST_GID
├── datasets/manifest.yaml
├── engine/
│   ├── medrecon_engine/
│   │   ├── core/                     # BaseOperator, Registry, ArtifactType, ExecutionContext, io.py, preview.py
│   │   ├── deid/                     # rules.yaml + pydicom 脱敏与 file_meta 同步处理器
│   │   ├── operators/                # preprocess / segment / reconstruct / mesh (纯 nibabel + scipy/skimage + trimesh)
│   │   ├── evaluation/               # 3D dice, iou, 网格几何对比
│   │   └── cli.py                    # 离线命令行 DAG 执行器
│   └── tests/                        # 32³ 合成 fixtures + test_geometry_golden.py + 各算子单测
├── backend/
│   ├── alembic/
│   ├── app/
│   │   ├── core/                     # config, security, storage (StorageBackend), logging
│   │   ├── models/  schemas/  api/v1/
│   │   ├── services/                 # dag_compiler, orchestrator, cache_resolver, lineage, report_builder
│   │   └── workers/                  # celery_app, tasks_ingest, tasks_orchestrate, tasks_compute, tasks_eval
│   └── tests/                        # 真实 PG/Redis 调度并发、缓存、取消与超时对账集成测试
├── frontend/src/
│   ├── api/                          # openapi-typescript 自动生成类型与请求客户端
│   ├── features/                     # auth, volumes, pipeline, viewer (syncViewerLayers), comparison, audit, users
│   └── pages/
├── deploy/                           # docker-compose.dev.yml, docker-compose.yml, nginx/default.conf, Dockerfile.*
├── scripts/                          # spike_coords.py, seed_users.py, seed_datasets.py, make_mock_phi_dicom.py
└── docs/
    ├── srs.md  architecture.md  api-contract.md  test-plan.md  domain-glossary.md
    ├── ai-workflow-log.md            # 从第 1 天起按“任务 → 提示词 → 产出 → 审查修正 → 测试证据”持续记录
    ├── modules/                      # 核心模块单页说明
    ├── defense-qa.md                 # 答辩高频追问预案
    └── adr/                          # 001 两队列 / 002 RAS+ 与算子纯 nibabel / 003 StorageBackend / 004 重试即重跑 / 005 轮询与 PG 单源状态
```

**开发与部署环境要点**：
- **首选 WSL2 一体化开发**：代码与数据置于 WSL2 原生文件系统（`~/medrecon-studio`、`~/medrecon-data`），FastAPI 与 Vite 在 WSL2 本机热重载，PG、Redis 与两类 Worker 由 `docker-compose.dev.yml` 启动。`.env` 显式定义 `HOST_UID=1000`、`HOST_GID=1000`（不依赖未导出的 shell 内置变量），Worker 容器配置 `user: "${HOST_UID:-1000}:${HOST_GID:-1000}"` 及 `HOME=/tmp`、`XDG_CACHE_HOME=/tmp/.cache`、`TMPDIR=/data/.tmp`，彻底杜绝宿主机与容器间的文件权限冲突。
- **备选 Windows 本机运行 FastAPI**：挂载宿主机目录到容器 `/data`（数据库只存相对 `storage_key`），Worker 开启 `WATCHFILES_FORCE_POLLING=true`。
- **生产 Nginx 配置**（`deploy/nginx/default.conf`）：设置 `client_max_body_size 512m;`、`proxy_request_buffering off;`、`proxy_read_timeout 300s;`。Docker Desktop / WSL2 建议分配 `6~8 GB` 内存。

---

## 8. MoSCoW 分级与 6 周排期（首周先解耦几何风险）

### 优先级边界
- **Must**：JWT（查库核验 `is_active`）+ 三角色 RBAC + `seed_users.py`；NRRD/NIfTI 流式入库 + HU 检查 + 按轴预览 + `seed_datasets.py`；9 个 Must 算子 + 2 套预设模板；`dag_compiler` + PG 行锁 `advance_run` + 内容哈希缓存 + `RUNNING` 超时对账；两队列 Celery + 1 s 轮询；React Flow + rjsf 编排器；NiiVue 阅片器（平滑预览 CT + `setColormapLabel` 离散掩码 + `SPACE=RAS` STL + 指标面板 + 下载）；Docker Compose 一键部署（含 Nginx `512m`）；黄金几何测试与调度集成测试。
- **Should**（严格按序推进，时间不足从末尾裁剪）：PG 单源协作式取消（`CANCELLING → CANCELLED`）与一键重跑 → 与 GT/历史产物对比评测（Dice/IoU/体积）→ 血缘视图 → 同步自包含 Base64 HTML 报告 + 截图上传 → 单主序列 DICOM Zip 入库脱敏 + `dicom_deid.zip` 导出 + 虚构 PHI 演示 → 审计日志页与管理员用户管理页 → NiiVue 3D 剖切面与着色切换。
- **Could**：种子点区域生长；HD95 / Chamfer 距离；ONNX 插件空壳与模型卡校验；登录失败限流；Playwright 主路径端到端测试；CI 检查算子改动与 `version` 同步。
- **Won't**：MRI、Three.js / GLB、MinIO、多序列自动裂变多病例、产物物理 GC、Refresh Token、WebSocket / SSE。

### 6 周排期与验收门禁（第 6 周固定为缓冲周）

| 周 | 阶段拆分 | 核心交付物 | 周末验收门禁 |
| :---: | :--- | :--- | :--- |
| **1** | **Day 1–2 离线几何突击**<br>**Day 3–7 最小全栈主干** | **Day 1–2**：`engine` 骨架、`io.save_nifti_deterministic`、`preview.py`、`spike_coords.py`、`test_geometry_golden.py`（零 DB/Web 依赖验证 `CTChest`）；<br>**Day 3–7**：Monorepo 与 `AGENTS.md`、compose dev、8 张表迁移、JWT 认证 + `seed_users.py`、`StorageBackend`、`q_compute` 异步 NRRD/NIfTI 入库 + `seed_datasets.py`、最小前端（登录 + 病例列表 + NiiVue 预览查看） | 黄金几何测试全绿；**NiiVue 与 3D Slicer 加载同一 `CTChest` 预览与 `SPACE=RAS` STL 方向/位置/体积重合截图存档**；浏览器可登录并查看入库后的 `CTChest` 三视图 |
| **2** | 算子内核与 DAG 调度引擎 | 9 个 Must 算子（纯 `nibabel/scipy/skimage/trimesh`）+ CLI；2 套预设模板；`dag_compiler` + `advance_run` + `execute_node`（含二次锁校验）+ 30 s 节流 `RUNNING` 超时对账 | 真实 PG/Redis 集成测试通过：并行汇聚不重派、缓存命中、`SKIPPED` 传播、杀掉 Compute Worker 后超时判 `FAILED` 且晚到进程不脏写；Slicer 复核骨骼与肺部输出 |
| **3** | 前端编排工作台与三维阅片 | OpenAPI TS 客户端生成；React Flow 编排器（`volume_source` + 端口类型连线校验）+ rjsf 动态参数表单 + 1 s 轮询进度与缓存标记；NiiVue `setColormapLabel` 掩码叠加 + STL 叠加 + 图层清理协调 + 指标面板与文件下载；RBAC 路由守卫 | 浏览器端到端跑通：“选择 `CTChest` → 运行骨骼/肺部模板 → 同坐标系联动查看 MPR 切片、掩码与 3D 网格 → 修改平滑迭代次数再跑，前序分割节点全部 0 ms 命中缓存” |
| **4** | Should 增强闭环 | 按 Should 顺序逐项交付（PG 取消/重跑 → `coronacases` GT Dice 对比 → 血缘图 → 截图上传与同步离线 HTML 报告 → 单主序列 DICOM 脱敏与 `dicom_deid.zip` 导出 → 审计与用户管理页） | 取消（`CANCELLING → CANCELLED`）与重跑测试通过；`coronacases` 肺部 Dice 对比可展示且刷新页面可恢复；导出的 `report.html` 断网单文件打开不裂图；`dicom_deid.zip` 核验 `file_meta` 无原始 UID 残留 |
| **5** | 生产容器化、测试与课程文档 | 生产 `docker-compose.yml`（Nginx `512m` + 前端静态站 + API + 两类 Worker + PG + Redis）、CI 流水线、SRS / ADR 001~005 / 接口契约 / 测试报告 / 答辩问答与演示剧本 | 干净环境执行 `docker compose up -d` + 初始化脚本后，大文件上传与全链路演示一次跑通 |
| **6** | 缓冲、扩容彩排与答辩准备 | 吸收前期延期项；演练 `--scale worker_compute=2` 并行扩容与停 Worker 故障恢复；制作 PPT 并完整彩排 | 脱离开发环境按答辩计时完整无卡顿彩排至少 2 次 |

---

## 9. 风险登记表

| 风险项 | 概率 | 影响 | 应对措施 |
| :--- | :---: | :---: | :--- |
| NiiVue 或 3D Slicer 对 STL / 掩码坐标或离散标签渲染存在细节差异 | 中 | 高 | 提至 **第 1 周 Day 1–2** 独立验证，不与 Web/DB 耦合；二进制 STL 写 `SPACE=RAS` 头，NiiVue 用 `setColormapLabel` |
| 全尺寸 CT 或不当重采样参数导致 Worker OOM 被杀 | 中 | 中 | `io.py` 强制 `int16/float32`；`isotropic_resample` 限制 `spacing >= 0.5mm` 与最大体素数；`marching_cubes` 限制最大面数；Compute Worker `-c 1` + `max_tasks_per_child=20` |
| 公开数据集外链慢、归一化假 HU 或选错感染覆盖版 GT | 中 | 高 | 本地固化 `CTChest` 与精选 `coronacases_001~010`（指定 `Lung_Mask`）并做 `sha256` 校验；入库自动做 HU 分布合理性警告 |
| 经典阈值局限（造影血管、气管连通、腹腔胃泡）或抽稀破坏水密性 | 高 | 低 | 体部掩码（禁用去边界）+ 肺部 X/Y 侧去边界 + 抽稀前先算 `pre_decimation_volume_cm3`；第 2 周实测微调并在文档中坦诚说明方法边界 |
| 前端 React Flow + NiiVue 状态联动复杂导致第 3 周延期 | 高 | 高 | 第 1 周即打通最小前端与 NiiVue 加载闭环；参数表单交由 `@rjsf/core` 自动生成；预留完整第 6 周缓冲 |
| AI 生成代码跨层耦合或破坏坐标/版本约定 | 中 | 中 | 仓库根目录放置 `AGENTS.md` 硬约束（算子层禁 SimpleITK、禁裸调 `get_fdata()`、统一 `save_nifti_deterministic`）；按“规格 → 单测 → 实现”推进 |

---

## 10. 答辩高频问答预案（持续维护于 `docs/defense-qa.md`）

1. **单人使用的课题项目，为什么设计异步双队列和多 Worker？**
   三维重建单次耗时数十秒至数分钟，同步 HTTP 会超时阻塞；拆分为 `q_default`（毫秒级 `advance_run` 控制面）与 `q_compute`（CPU 密集型算子计算面）可防止全部计算 Worker 满载时调度与状态推进被饿死；现场可演示 `--scale worker_compute=2` 并行加速双分支 DAG，以及强杀计算 Worker 后的故障隔离与超时对账。
2. **为什么用 1 s 轮询 + PG 单源取消，而不用 WebSocket 和 Redis 取消键？**
   以 PostgreSQL 为**唯一状态真源**（ADR-005），消除 PG 与 Redis 双写不一致、Redis 重启丢取消信号以及 WebSocket 断线丢事件三大分布式隐患；算子内按 2 s 节流主键查询 PG 耗时不足 `0.3 ms`，前端刷新或重连天然自愈。
3. **为什么算子层全部统一用 `nibabel + scipy/skimage` 而不混用 `SimpleITK`？**
   医学影像最常见的方向翻转事故源于 ITK（LPS / `z,y,x`）与 NIfTI（RAS+ / `i,j,k`）混用，且 ITK 写出 `.nii.gz` 会重写 `qform/sform` 并破坏确定性 gzip 头。将外部格式转换收敛在入库一步，算子层 100% 运行在 `nibabel` RAS+ 体系并经 `DeterministicGzipFile(mtime=0)` 唯一出口落盘，同时保证了空间对齐与内容哈希缓存稳定（ADR-002）。
4. **如何证明三维模型的物理尺寸和空间位置是准确的？**
   三层证据链：① 黄金球体几何单测（覆盖各向异性层厚与负行列式翻转矩阵，体积误差 `< 2%`）；② 按轴独立降采样仿射公式保证预览图与原图物理包围盒及中心严格重合；③ 导出带 `SPACE=RAS` 头的二进制 STL 在 NiiVue 与 3D Slicer 中交叉验证完全重合。
5. **入库转成 NIfTI 后原件已删，DICOM 脱敏还有什么实际价值？**
   隔离区原件在处理完毕后立即销毁（防原始 PHI 落库）；同时对主序列执行规则表脱敏（含 `file_meta` `(0002,0003)` UID 同步重映射、私有标签清除与非零负向日期偏移）并产出可下载的 `dicom_deid.zip` 供下游临床工具链使用，配合不含明文的 `deid_report` 与审计日志形成完整隐私闭环。
6. **为什么失败重试要新建一个 Run 而不是在原节点上回退状态？**
   节点状态机只前进不回退，确保每次实验运行记录与审计轨迹不可篡改（ADR-004）；依托节点级内容寻址缓存，新建 Run 会自动 0 ms 复用前序已成功节点，仅重算失败节点及其下游。
