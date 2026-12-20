# AGENTS.md — MedRecon Studio AI 协作规范

本文件是所有 AI 编程会话的硬约束。架构依据：[docs/architecture.md](docs/architecture.md)（v2.5 封版）。若规范与蓝图冲突，以蓝图为准，并提醒用户补一份 ADR。

## 0. 工作方式

- 按“规格 → 接口 → 单测 → 实现”推进；每个模块完成后必须带测试证据。
- 每次任务在 `docs/ai-workflow-log.md` 追加一条：任务 → 提示词要点 → 产出 → 发现的问题 → 修正 → 测试证据。
- **不得擅自扩大范围**：不引入蓝图 Won't 列表中的技术（MRI、Three.js/GLB、MinIO、WebSocket/SSE、Refresh Token、物理 GC、多序列自动拆分）。
- **不得用新增机制修补极端分支**：如需新增表字段、状态、Redis 键或队列，先停下说明理由，等用户确认。

## 1. 分层红线

- `engine/medrecon_engine/` **禁止**依赖 FastAPI、SQLAlchemy、Celery、Redis 或任何 `backend/` 代码；必须能通过 `python -m medrecon_engine run` 单独运行。
- `backend/app/api/` 只做参数校验与调用 `services/`；业务逻辑放在 `services/`；数据库访问只经 `models/`。
- 文件读写只经 `StorageBackend`；数据库只存相对 `storage_key`，禁止存绝对路径。
- PostgreSQL 是**唯一状态来源**（包括取消状态）。Redis 只用作 Celery Broker 和 `reconcile:throttle:{run_id}` 节流键，禁止新增其他业务状态键。

## 2. 坐标与 I/O 红线（医学正确性）

- 所有持久化的体数据、掩码、网格统一为 **RAS+ 毫米**坐标。
- **算子层（`operators/`）禁止 import `SimpleITK`**。SimpleITK / pydicom / pynrrd 只允许在入库转换（`deid/` 与 `tasks_ingest`）中使用。
- affine 只从 nibabel `img.affine` 获取；数组轴序固定为 nibabel `(i, j, k)`，RAS+ 下轴位切片是 `arr[:, :, k]`。
- 禁止裸调 `img.get_fdata()`（默认 float64）；读取必须指定 `dtype=np.float32`，掩码一律 `uint8`。
- 所有 `.nii.gz` 必须经 `io.save_nifti_deterministic` 写出（新建 header、`set_slope_inter(1, 0)`、sform/qform 同步、gzip `mtime=0`）。禁止直接调用 `nib.save` 或 `sitk.WriteImage`。
- 转 `int16` 前必须先 `nan_to_num → rint → clip(-32768, 32767)`。
- 重采样统一使用 `nibabel.processing.resample_from_to`：CT 用 `order=1, cval=-1024`，掩码用 `order=0, cval=0`。
- `marching_cubes` 不传 `spacing`；补边后顶点减 1，再左乘 affine；`det(affine[:3,:3]) < 0` 时翻转面朝向。
- 二进制 STL 的 80 字节头写入 `MedRecon binary STL SPACE=RAS`，**不得以 `solid` 开头**。

## 3. 算子与缓存红线

- 算子行为、默认参数或输出格式有任何变化，**必须升级 `BaseOperator.version`**，否则缓存会返回旧结果。
- 算子参数必须用 Pydantic 模型定义；带物理意义的参数要注明单位（`_mm`、`_mm3`、`_hu`）。
- `segment.morph_lcc` 的默认值是 `remove_border_axes="none"`，只有肺实质节点才显式使用 `"xy"`。
- 业务错误要抛出可读错误码（如 `EMPTY_MASK`、`MESH_TOO_DENSE`、`VOLUME_TOO_LARGE`），禁止把底层异常直接返回给前端。

## 4. 调度红线

- `advance_run` 必须在 `SELECT … FOR UPDATE` 事务中运行；任务投递放在事务提交**之后**，并且每个节点的投递异常要单独捕获。
- `execute_node` 在认领时校验 `status == QUEUED`；落盘提交前必须**再次加锁**，校验 `status == RUNNING` 且 Run 未被取消，否则丢弃结果。
- 超时对账只处理 `RUNNING` 超时，不做 `QUEUED` 自动重发。
- 状态机只前进不回退；重试 = 基于同一快照新建 Run。

## 5. 前端红线

- NiiVue 保持全局线性插值（`setInterpolation(false)`）；掩码使用 `nv.volumes[i].setColormapLabel(cmap)`（或 `loadVolumes` 的 `colormapLabel` 字段）离散配色，禁止给 `nv.setColormapLabel` 传数字索引；开启放射学视角 `setRadiologicalConvention(true)` 并设 `setMeshThicknessOn2D(2.0)` 避免 2D 切片全深度投影；没有网格时显式调用 `loadMeshes([])`。
- 十字线坐标 `data.mm` 为 `Float32Array`，格式化时使用 `Array.from(data.mm, (v) => Number(v).toFixed(2))`。
- 复用同一个 Niivue 实例；Blob URL 在 `await` 加载完成后才 revoke；加载逻辑只依赖 `artifact.id`，不依赖轮询返回的对象引用。
- API 类型只用 `openapi-typescript` 生成，禁止手写重复的接口类型。

## 6. 安全红线

- 日志、`deid_report`、审计详情中**禁止**出现原始 PHI 明文。
- DICOM 重映射 `SOPInstanceUID` 时必须同步更新 `file_meta.MediaStorageSOPInstanceUID`。
- 密钥只从环境变量读取；`.env` 不得提交到仓库。
