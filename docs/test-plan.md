# MedRecon Studio — 软件测试方案与质量验收矩阵（v3.2 · 定位 A 收束版）

> 本文档定义 `MedRecon Studio` 的分层测试策略、已通过的 Week 1–4b 实测质量基线、Phase B 增量测试用例及生产上线门禁。

---

## 1. 测试金字塔与分层策略

| 层级 | 工具与运行环境 | 运行速度 | 覆盖目标 |
| :--- | :--- | :---: | :--- |
| **L1：算子与几何黄金单测** | `pytest engine/tests -v`（纯离线合成体数据，零 DB/网络） | `< 10 s` | 坐标系与仿射变换、确定性 NIfTI、STL `SPACE=RAS` 头、9 个算子、DAG 静态校验、CLI 离线执行、DICOM 脱敏、3D 评测、AST 分层卫生 |
| **L2：后端真实 PG + Redis 集成测试** | `pytest backend/tests -v`（独立测试库 `medrecon_test` + Redis） | `< 15 s` | 认证与实时吊销、4 角色 RBAC、私有项目白名单隔离、并发汇聚防重派、缓存命中与失效、协作式取消、超时对账与二次锁防僵尸、脱敏与 HTML 报告、质控预检引擎 |
| **L3：真实 CT 精度交叉验证** | `scripts/spike_coords.py` + `medrecon_engine run` + **3D Slicer 5.12.4** | 按需 | `CT-chest.nrrd`（已验证）与 `coronacases_001`（待补录真实 `sha256` 与 `Lung_Mask` Dice 基线） |
| **L4：前端契约与构建检查** | `npm run gen:api && npm run typecheck && npm run build` | `< 15 s` | OpenAPI → TS 类型零漂移与生产包零报错构建 |
| **L5：浏览器端到端验收** | 混合环境或生产 `docker compose up -d`（Chrome/Edge 1440×900） | 每阶段末 | 模拟 4 角色全流程，确认 `0` 控制台/WebGL 错误、`0` 异常 4xx/5xx |

---

## 2. 已通过的质量基线证据（Week 1–4b 回归红线）

以下已验收通过的测试项为**永久回归红线**：

1. **引擎单测（`engine/tests`）**：`27 passed`（含黄金 `20 mm` 球体体积误差 `< 2%`、预览中心偏差 `0.0 mm`、确定性 SHA-256、`SPACE=RAS` 80 字节头、9 个算子、3D Dice/IoU、DICOM PS3.15 脱敏与 Zip Slip/Bomb、AST 分层卫生零 `SimpleITK`/Web/DB 导入）。
2. **`CT-chest.nrrd` 临床重建与 3D Slicer 5.12.4 交叉验证**：
   - 离线 CLI：`ct_bone_recon` **`43.54 s`**（`373.16 cm³`，`617,238 → 300,000` 面）；`ct_lung_recon` **`32.33 s`**（`6502.53 cm³`，`943,206 → 300,000` 面）；
   - Docker 双队列端到端（第 2 周 `smooth_1.iterations 10 → 15`）：全量 **`56.70 s`** → 缓存复用 **`7.27 s`**（7/9 节点 `0 ms`）；
   - 前端工作台“载入改参再跑”（第 3 周 `smooth_1.iterations 10 → 18`）：缓存复用 **`8.20 s`**（7/9 节点 `0 ms`）；
   - NiiVue 0.46 与 3D Slicer 5.12.4 交叉核对截图归档于 `docs/assets/`。
3. **后端 PG + Redis 集成测试（`backend/tests`）**：`31 passed`（含原 20 项并发/死锁/缓存/超时/僵尸锁 + Phase 4a `TC-C01~C06` + Phase 4b `TC-B01/B02/B03/B06/B08`）。

---

## 3. 核心增量测试用例矩阵

### 3.1 Phase 4a（已通过）
| 用例编号 | 模块 | 验证场景 | 预期结果 |
| :--- | :--- | :--- | :--- |
| `TC-C01` | 协作式取消 | Run 运行中调用 `POST /runs/{id}/cancel` | `CANCELLING →` 节点中止标 `CANCELLED` → 下游 `SKIPPED` → Run `CANCELLED` |
| `TC-C02` | 同快照重跑 | `POST /runs/{id}/rerun` | 生成新 Run（`parent_run_id` 关联原 Run），前序节点 `cache_hit=True, duration_ms=0` |
| `TC-C03` | GT 对比评测 | 双掩码/双网格对比（含已引用 GT `409`） | 异步产出 3D Dice/IoU/体积差；跨病例返 `400`；已引用 GT 覆盖返 `409` |
| `TC-C04` | DICOM 脱敏安全 | 上传 `make_mock_phi_dicom.py` 生成的虚构 PHI Zip | `deid_report`、日志与 `dicom_deid.zip`（含 `(0002,0003)`）零明文 PHI 残留 |
| `TC-C05` | 离线 HTML 报告 | 导出 `report.html` 后断网打开 | Base64 截图清晰不裂图、全内联样式、防外泄水印与免责声明 |
| `TC-C06` | 账号即时吊销 | 停用用户后携旧 Token 请求 | 立即返 `401/403` |

### 3.2 Phase A（已通过 · 定位 A 已同步更新 `TC-B06`）
| 用例编号 | 模块 | 验证场景 | 预期结果 |
| :--- | :--- | :--- | :--- |
| `TC-B01` | 向后兼容迁移 | `alembic upgrade head`（`0002`）后回归 | 既有 `volumes` 归入 `default (SHARED)`，Week 1–4a 全绿 |
| `TC-B02` | 私有项目白名单 | `PRIVATE` 项目仅加技师 A，用户 B 列表与直连 | 列表隐藏；直连返 `403 PROJECT_ACCESS_DENIED` 并写审计 |
| `TC-B03` | 4 角色与证件/手机拦截 | `CLINICIAN` 建脱敏受试者并提委托单；录入 18 位身份证/11 位手机号；越权调编排或 `DICOM_ZIP` | 正常提单；证件/手机号正则拦截返 `400 PHI_INPUT_REJECTED`；越权返 `403` |
| `TC-B06` | 离线质控预检与持久化 | ① `recon_qc_precheck`（`PRINT_3D` + 非水密 + 层厚预警 + 面数超限）；② `benchmark_protocol`（声明有 GT 但无对比记录）；③ 历史 `trauma_triage` 记录重算 | ① 判 `BLOCK` 并持久化；② 判 `PARTIAL`；③ 自动规范为 `recon_qc_precheck` 并带提示，无急救抢救文案 |
| `TC-B08` | 登录限流与元数据维护 | 连续 6 次错误密码；分类启停；模板 `PATCH` 元数据 | 第 6 次返 `429 LOGIN_RATE_LIMITED`；分类/模板启停生效 |

### 3.3 Phase B（待实施 · `0003` 迁移）
| 用例编号 | 模块 | 验证场景 | 预期结果 |
| :--- | :--- | :--- | :--- |
| `TC-B04` | 门禁一脱敏放行 | 上传 DICOM 进入 `PENDING_DEID_REVIEW`，未放行直接 `POST /runs`；确认放行后再发起 | 未放行返 `409 DEID_REVIEW_REQUIRED`；放行后转 `READY` 正常重建 |
| `TC-B05` | 门禁二质控与 SoD | 技师自审本人 Run；`REVIEWER` 填 RAS 坐标批注打回返工再签收 | 自审返 `403/409 SOD_VIOLATION`；打回必填原因；签收结论同步写入报告 |
| `TC-B07` | 批量跑批与回收站 | 1 模板 × 3 病例发起 Batch；软删后于回收站恢复 | 汇总计数准确；恢复后无唯一索引冲突 |
| `TC-B09` | 审阅转派与加急 SLA | `REVIEWER` 转派待审单；造超 SLA 时长 `URGENT` 委托单 | 新审阅员立即可见；工作台标红 `SLA 超时`（SLA 小时数从 `system_settings` 读取） |

> 注：原 `TC-B10`（全站聊天 `@提及`/2 分钟撤回）、`TC-B11`（CSV 批量导入/二维码）随定位 A 收束已延后至 v2.0，不再作为本期门禁。

---

## 4. 生产交付与 CI 门禁（待落地）

当前仓库尚无 `.github/workflows/ci.yml`；计划于 Phase B 补齐 GitHub Actions 自动执行：
1. `engine`: `pytest engine/tests -v`（离线秒级通过）；
2. `backend`: 启动 PG 16 + Redis 7 Service → `alembic upgrade head` → `pytest backend/tests -v`；
3. `frontend`: `npm ci && npm run typecheck && npm run build`。

最终演示前须在**干净环境**跑通 `deploy/docker-compose.yml` 全栈剧本，并补齐 `datasets/manifest.yaml` 中 `coronacases_001` 真实 CT 的 GT Dice 基准记录。
