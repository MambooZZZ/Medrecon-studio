# MedRecon Studio — 软件测试方案与质量验收矩阵（v3.0）

> 本文档定义 `MedRecon Studio` 的分层测试策略、已通过的 Week 1–3 实测质量基线、Week 4–6 临床平台大改增量测试用例及生产上线门禁。

---

## 1. 测试金字塔与分层策略

| 层级 | 工具与运行环境 | 运行速度 | 覆盖目标 |
| :--- | :--- | :---: | :--- |
| **L1：算子与几何黄金单测** | `pytest engine/tests -v`（纯离线 `32³` 合成体数据，零 DB/网络） | `< 10 s` | 坐标系与仿射变换、确定性 NIfTI、STL `SPACE=RAS` 头、9 个算子、DAG 静态校验、CLI 离线执行、分层 AST 卫生检查 |
| **L2：后端真实 PG + Redis 集成测试** | `pytest backend/tests -v`（连接独立测试库 `medrecon_test` + Redis） | `< 15 s` | 认证与实时吊销、4 角色 RBAC、私有项目白名单隔离、制审分离 SoD、并行汇聚防重派、缓存命中与失效、协作式取消、`RUNNING` 超时对账与二次锁防僵尸、脱敏与双格式报告 |
| **L3：临床精度交叉验证** | `scripts/spike_coords.py` + `medrecon_engine run` + **3D Slicer 5.12.4** | 按需 | `CT-chest.nrrd` 与 `coronacases` 真实 CT 方向/位置/体积交叉核对与 3D Dice 基线 |
| **L4：前端契约与构建检查** | `npm run gen:api && npm run typecheck && npm run build` | `< 15 s` | 保障 OpenAPI → TS 类型零漂移与生产包零警告构建 |
| **L5：浏览器端到端临床剧本验收** | 真实混合环境或生产 `docker compose up -d`（Chrome/Edge 1440×900） | 每阶段末 | 完整模拟临床医师/技师/质控医师/管理员 4 角色全流程，确认 `0` 控制台/WebGL 错误、`0` 异常 4xx/5xx |

---

## 2. 已通过的质量基线证据（Week 1–3 回归红线）

以下已验收通过的测试项为**永久回归红线**，后续任何增量开发（`0002` / `0003` 迁移与业务大改）均不得破坏：

1. **引擎黄金与算子单测（`engine/tests`）**：`21 passed`（含 `20 mm` 黄金球体在各向同性/各向异性/负行列式 affine 下体积误差 `< 2%`；厚层预览中心偏差 `0.0 mm`；确定性 SHA-256；`SPACE=RAS` 80 字节头；`EMPTY_MASK` / `VOLUME_TOO_LARGE` / `MESH_TOO_DENSE`；AST 分层卫生确认零 `SimpleITK`/Web/DB 导入）。
2. **`CT-chest.nrrd` 临床重建与 3D Slicer 5.12.4 交叉验证**：
   - `ct_bone_recon` 耗时 `43.54 s`（掩码体积 `373.16 cm³`，`617,238 → 300,000` 面）；
   - `ct_lung_recon` 耗时 `32.33 s`（掩码体积 `6502.53 cm³`，`943,206 → 300,000` 面）；
   - NiiVue 0.46 与 3D Slicer 5.12.4 方向、贴合度交叉核对截图已归档于 `docs/assets/`。
3. **后端 PG + Redis 集成测试（`backend/tests`）**：`20 passed`（含多线程并发 `advance_run` 验证汇聚不重派、死锁修复后全局行锁顺序 `pipeline_runs → node_executions`、缓存命中 0 ms 与物理文件缺失自动失效、`SKIPPED` 传播、Broker 异常收敛、30 s 节流超时对账与晚到僵尸 Worker 二次锁丢弃）。
4. **Docker 双队列真实 E2E 与 7 页前端巡检**：全量骨骼重建 `56.70 s`，改平滑参数缓存复用 `7.27 s`（7/9 节点 0 ms）；前端 `npm run typecheck && npm run build` 全绿，7 页 1440×900 视觉与交互零报错。

---

## 3. Week 4–6 增量核心测试用例矩阵

### 3.1 核心闭环补全（Week 4a）
| 用例编号 | 模块 | 验证场景 | 预期结果 |
| :--- | :--- | :--- | :--- |
| `TC-C01` | 协作式取消 | Run 运行中调用 `POST /runs/{id}/cancel` | Run 进入 `CANCELLING` → 活跃节点 2 s 内中止标 `CANCELLED` → 下游标 `SKIPPED` → Run 收敛 `CANCELLED` |
| `TC-C02` | 同快照重跑 | 失败或已完成 Run 调用 `POST /runs/{id}/rerun` | 生成新 Run（`parent_run_id` 指向原 Run），已成功前序节点 `cache_hit=True, duration_ms=0` |
| `TC-C03` | GT 对比评测 | `coronacases` 肺部掩码 vs `Lung_Mask`（合并 `{1,2}`） | 异步产出 3D Dice/IoU/体积差；跨病例或跨类型对比返 `400`；已引用 GT 覆盖返 `409` |
| `TC-C04` | DICOM 脱敏安全 | 上传 `make_mock_phi_dicom.py` 生成的虚构 PHI Zip | `deid_report`、后端日志与 `dicom_deid.zip`（含 `file_meta` `(0002,0003)`）零原始姓名/医院/UID 残留；日期向过去偏移 `30~364` 天 |
| `TC-C05` | 离线 HTML 报告 | 导出 `report.html` 后断网用本地浏览器打开 | 排版完整、Base64 截图清晰不裂图、含脱敏摘要/参数/指标，打印 PDF 正常 |
| `TC-C06` | 账号即时吊销 | 管理员停用某用户后，该用户携旧 Token 请求接口 | 立即返回 `401/403` |

### 3.2 成熟医院平台业务大改（Week 4b–5a）
| 用例编号 | 模块 | 验证场景 | 预期结果 |
| :--- | :--- | :--- | :--- |
| `TC-B01` | 向后兼容迁移 | 执行 `alembic upgrade head`（`0002` + `0003`）后重跑 Week 1–3 全部测试 | 既有 `volumes` 自动回填至 `default (SHARED)` 项目，Week 1–3 全量测试零修改 100% 通过 |
| `TC-B02` | 私有项目白名单隔离 | 管理员建 `PRIVATE` 项目并只加技师 A；用户 B 查询列表与直连该项目病例/Run/文件 | 用户 B 列表中不可见；直连任何关联资源返回 `403 PROJECT_ACCESS_DENIED` 并写审计日志；默认 `SHARED` 项目全员可见不变 |
| `TC-B03` | 4 角色与防明文 PHI | `CLINICIAN` 建脱敏患者并提申请单；尝试在患者表单输入 18 位身份证/11 位手机号；尝试调用 `/workbench` 或签收接口 | 正常提单成功；疑似明文 PHI 返 `400 PHI_INPUT_REJECTED`；越权调用编排或签收返 `403` |
| `TC-B04` | 门禁一脱敏放行 | 上传 DICOM 进入 `PENDING_DEID_REVIEW`，未放行直接 `POST /runs`；技师确认放行后再 `POST /runs` | 未放行返 `409 DEID_REVIEW_REQUIRED`；放行后状态变 `READY` 且正常发起重建 |
| `TC-B05` | 门禁二质控与 SoD | 技师自审自己触发的 Run；`REVIEWER` 自提申请单并验收技师重建的 Run；`REVIEWER` 填 RAS 坐标批注打回返工再签收 | 技师自审返 `403/409 SOD_VIOLATION`；`REVIEWER` 验收技师成品正常通过；打回不填原因拦截；签收结论自动写入 HTML & Word `.docx` 报告 |
| `TC-B06` | 规则建议持久化 | 填写临床评估点击「保存并生成参考建议」，刷新页面与导出 Word 报告 | 评估与带免责声明的参考建议持久化留存，Word `.docx` 用本地 Office/WPS 打开图文完整 |
| `TC-B07` | 批量跑批与回收站 | 1 模板 × 3 病例发起 Batch；软删除病例后于回收站点击恢复 | Batch 汇总计数准确；软删后主列表隐藏，恢复后完整可见且不触发编号唯一冲突 |
| `TC-B08` | 登录限流与会诊隔离 | 连续 6 次错误密码登录；非白名单成员拉取私有项目会诊消息 | 第 6 次返 `429 LOGIN_RATE_LIMITED`；无权会诊拉取返 `403` |
| `TC-B09` | 审阅转派与加急 SLA | `REVIEWER` 将待审单转派另一位医师；造一条超 4h 未处理的 `URGENT` 申请单 | 新医师待办立即可见、原医师不可再决断；工作台置顶标红 `SLA 超时` |
| `TC-B10` | 聊天 `@提及` 与 2 分钟撤回 | 消息含 `@张主任`；发送后 30 s 内撤回 vs 3 分钟后撤回 | 目标用户收到未读通知；30 s 内撤回成功标“已撤回”，3 分钟后返 `409` |
| `TC-B11` | 水印、强踢与 CSV 导入 | 导出的 HTML/Word 检查水印；管理员强踢账号；上传含 1 行重复名的 CSV；访问私密病例二维码链接 | 报告含导出人+时间水印；被踢账号旧 Token 立即返 `401`；CSV 返回精确行级错误；扫码未登录/无权均被拦截 |

---

## 4. 生产交付与 CI 门禁

GitHub Actions（`.github/workflows/ci.yml`）在每次提交自动执行：
1. `engine`: `ruff check` + `pytest engine/tests -v`（离线秒级通过）；
2. `backend`: 启动 PG 16 + Redis 7 Service → `alembic upgrade head` → `pytest backend/tests -v`；
3. `frontend`: `npm ci && npm run typecheck && npm run build`。

最终答辩前须在**干净环境**执行 `docker compose -f deploy/docker-compose.yml up -d` + 种子初始化，完整走通 SRS §5.2 的端到端临床剧本至少 2 遍。
