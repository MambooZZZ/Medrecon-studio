# ADR-002：统一 RAS+ 毫米世界坐标、算子层纯 nibabel 体系与确定性 I/O

- **状态**：已验收（量化验证与 3D Slicer 5.12.4 / NiiVue 0.46 目视交叉核对均已通过）
- **日期**：2026-12-20
- **关联蓝图**：[docs/architecture.md](../architecture.md) v2.5 §4.2

## 背景

医学影像管线中最易发生的严重错误是坐标系翻转（DICOM/NRRD 常用 **LPS**、NIfTI 世界坐标用 **RAS+**、ITK 数组轴序为 `(z, y, x)` 而 nibabel 为 `(i, j, k)`）、`marching_cubes` 忘记仿射变换导致体积单位错乱、以及 gzip 头写入时间戳导致内容寻址缓存失效。

## 决策

1. **统一世界坐标**：所有持久化体数据、掩码与三维网格统一使用 **RAS+ 毫米**坐标。
2. **算子层纯 nibabel 化**：`engine/medrecon_engine/core/` 与 `operators/` 禁止引入 `SimpleITK`（及 Web/DB/Queue 依赖），固定使用 `(i, j, k)` 数组与 `nibabel` `4×4` `affine`。NRRD/DICOM 到 RAS+ 的转换仅在入库脚本/层完成（读取 NRRD 时 `affine[:3, :3] = space_directions.T`，LPS→RAS 左乘 `diag(-1, -1, 1, 1)`）。
3. **确定性 NIfTI 写出**：所有 `.nii.gz` 必须经 `io.save_nifti_deterministic` 写出（新建 header、`scl_slope=1.0`、`scl_inter=0.0`、同步 `sform/qform` code=1、gzip `mtime=0` 且 `filename=""`、原子写盘）。
   - **实测补充（`nibabel 5.5.0`）**：`to_file_map` 会在磁盘二进制头字节 `[112:120]` 如实写入 `(1.0, 0.0)`；`nib.load()` 回读时会自动将缩放参数放入 `img.dataobj.slope / inter` 并清空内存 `img.header.get_slope_inter()` 为 `(None, None)` 以防二次缩放。
4. **防溢出转换与预览对齐**：转 `int16` 前先 `nan_to_num(-1024) → rint → clip(-32768, 32767)`；预览网格按轴独立降采样（上限 `256`），保护厚层 CT 的 Z 轴分辨率。
5. **网格生成与 STL 头部**：`marching_cubes` 不传 `spacing`，先补 1 体素 `0` 边界，顶点减 `1` 后左乘 `affine`；当 `det(affine[:3,:3]) < 0`（或闭网格体积为负）时调用 `mesh.invert()`；二进制 STL 80 字节头写入 `MedRecon binary STL SPACE=RAS`（不以 `solid` 开头）。

## 量化验证证据

### 1. 黄金几何单元测试（`pytest engine/tests -v`）

- 结果：**8 passed**（`2.94s`，Python 3.12.4、`numpy 2.5.5`、`nibabel 5.5.0`、`scikit-image 0.26.0`、`trimesh 5.2.5`、`fast-simplification 0.2.0`）。
- 覆盖项：
  - `20 mm` 球体（各向同性 `1×1×1 mm`、各向异性 `0.7×0.7×2.5 mm`、负行列式反射 affine `det=-1`）：全部 `is_watertight=True`、`volume > 0`、体积误差 `< 2%`。
  - 全零掩码抛出 `EMPTY_MASK`。
  - 厚层 CT `(512, 512, 80)` 预览形状保持 `(256, 256, 80)`，物理中心误差 `< 1e-4 mm`；掩码预览 `uint8` 仅含 `{0, 1}`。
  - 确定性写出跨文件名、跨秒两次 `SHA-256` 完全一致；磁盘二进制头 `[112:120]` 为 `(1.0, 0.0)`；`to_int16_safe` 无溢出回绕。
  - 二进制 STL 前 80 字节精确等于 `MedRecon binary STL SPACE=RAS` 补零填充，且不以 `solid` 开头。
  - 分层卫生 AST 检查：`core/` 与 `operators/` 无禁用依赖、无直接 `nib.save(` 调用。

### 2. `CT-chest.nrrd` 离线坐标实验（`scripts/spike_coords.py`）

- 输入：`datasets/raw/CT-chest.nrrd`（42.19 MB，SHA-256 `4507b664690840abb6cb9af2d919377ffc4ef75b167cb6fd0f747befdb12e38e`，源空间 `left-posterior-superior`）
- 标准化输出 `raw.nii.gz`：方向码 `RAS`，`shape=[512, 512, 139]`，`spacing=[0.7617, 0.7617, 2.5] mm`，`affine_det=1.45054`，`HU=[-3024.0, 3071.0]`（`hu_valid=true`），文件 `35.82 MB`，SHA-256 `7fc3033b8273ed5e88b444e1f792ea009bd0489714b419e02ba5e7834477b03c`
- 预览输出 `raw.preview.nii.gz`：`shape=[256, 256, 139]`（Z 轴未砍半），`spacing=[1.5234, 1.5234, 2.5] mm`，**`center_error_mm=0.0`**，文件 `9.17 MB`
- 骨掩码（`>= 300 HU`）：`369,885` 体素，物理体积 `536.5328 cm³`
- 骨网格 `bone_mesh.stl`：`1,304,500` 面 → 抽稀至 `299,998` 面（`15.00 MB`），`bbox_max_deviation_mm=1.7065 mm`（小于 1 层 Z 间距 `2.5 mm`），`stl_header_ascii="MedRecon binary STL SPACE=RAS"`（`stl_header_ok=true`），`surface_area_cm2=6005.1603`

### 3. 实验中发现的真实数据现象（供第 2 周参考）

1. **`hu_min = -3024.0`**：真实 CT 的圆形视野外存在 `-3024 HU` 填充值，再次印证 v2.5 移除肺部预设前置 `hu_clip[-1024, 600]` 的必要性。
2. **未清洗原始阈值骨网格 `is_watertight_before = false`**：`body_count = 1074`、`is_winding_consistent = True`、`abs_volume_cm3 = 517.8516 cm³`（vs 掩码体积 `536.5328 cm³`）。即使补 1 体素零边界，噪声碎块仍可能形成 Marching Cubes 非流形接触导致 `trimesh` 判定非水密；因此第 2 周仍需保留 `MASK_LABEL` 物理体积指标，并允许网格 `volume_cm3` 为 `null`。

## NiiVue 0.46 实测 API 细节（第 3 周前端开发直接复用）

1. **离散标签配色**：需在掩码体对象上调用 `nv.volumes[i].setColormapLabel(cmap)`（或直接作为 `loadVolumes` 项的 `colormapLabel` 字段传入）；不可向 `nv.setColormapLabel` 传整数索引 `1`，否则红膜掩码不生效。
2. **2D 切片网格交线**：默认 `meshThicknessOn2D` 为无限大，2D 切片会全深度投影整副 3D 骨骼；应显式设置 `nv.setMeshThicknessOn2D(2.0)`（及 `nv.opts.meshThicknessOn2D = 2.0`），仅显示切片 ±2 mm 内的网格交线轮廓。
3. **临床放射学视角**：默认 NiiVue 为神经学视角（`L` 在左），与 3D Slicer 默认放射学视角（`R` 在左）镜像相反；应开启 `nv.setRadiologicalConvention(true)` 保持与 3D Slicer 及临床 CT 阅片习惯一致。
4. **十字线坐标格式化**：`onLocationChange` 回调中的 `data.mm` 为 `Float32Array`，直接 `.map(v => v.toFixed(2))` 会被强转回浮点数造成超长小数；应改用 `Array.from(data.mm, (v) => Number(v).toFixed(2))`。

## 人工目视交叉核对结果（已验收）

- [x] **NiiVue 加载验证**（[week1-niivue-ctchest.jpg](../assets/week1-niivue-ctchest.jpg)）：轴/冠/矢三视图背景 CT 平滑无方块锯齿，头脚（`S` 上）、前后（`A` 上 `P` 后）正确，`bone_mesh.stl` 肋骨/锁骨/椎体与 CT 骨皮质严格贴合。
- [x] **3D Slicer 5.12.4 交叉核对**（[week1-slicer-ctchest.jpg](../assets/week1-slicer-ctchest.jpg)）：`raw.preview.nii.gz` 与 `bone_mesh.stl`（`SPACE=RAS`）方向完全一致（3D 胸廓直立、`R` 在左 `S` 在上，心尖与左胸壁电极片均在患者左侧），无 X/Y 翻转。
- [x] **对比截图存档**：已归档至 `docs/assets/week1-niivue-ctchest.jpg` 与 `docs/assets/week1-slicer-ctchest.jpg`。

| NiiVue 0.46 多平面 + STL 叠加 | 3D Slicer 5.12.4 交叉核对 |
| :---: | :---: |
| ![NiiVue CTChest](../assets/week1-niivue-ctchest.jpg) | ![3D Slicer CTChest](../assets/week1-slicer-ctchest.jpg) |
