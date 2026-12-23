# ADR-006：从 v2.5 重建工作台底座升级为 v3.0 成熟医院临床影像质控与辅助诊疗平台

- **状态**：已提议并定稿（授权修订 `docs/architecture.md` v2.5 → v3.0、`docs/srs.md` v1.1 → v2.0 与 `AGENTS.md`）
- **日期**：2026-12-21
- **关联文档**：[docs/architecture.md](../architecture.md) v3.0、[docs/srs.md](../srs.md) v2.0、[docs/ui-ux-design-spec.md](../ui-ux-design-spec.md)

## 背景与触发证据

第 1~3 周已完成 `medrecon-engine` 9 个经典算子、RAS+ 黄金几何与 3D Slicer 交叉验证、PG+Redis 双队列并发调度与节点缓存、React Flow 编排与 NiiVue 2D/3D 阅片器及 Tailwind v4 浅色医疗风界面。

但第 3 周验收复盘发现：**当前系统虽在算法与异步调度工程上稳健，但在产品形态上仍局限于“病例列表 → 编排运行 → 结果阅片”三步工具链，缺少真实医院日常投入使用所需的临床业务闭环**（如脱敏患者档案、临床重建申请单与病历记录、结构化评估与规则参考建议、质控审阅与返工签收、病例会诊讨论、统计分析看板、项目白名单隔离、回收站与系统运维治理）。参考真实医院辅助诊断平台规格说明书（唐都医院创伤辅助诊断平台反向梳理文档）后，确认需对**业务域、数据模型、页面架构与配套软件工程文档**进行系统性升级。

## 决策

1. **严守已验证技术底座不动摇（零推翻重来）**：
   - 保留已通过全部测试的 `medrecon-engine`（纯 `nibabel/scipy/skimage/trimesh`）、FastAPI 分层架构、PostgreSQL 单源状态、Redis + Celery 双队列、`StorageBackend`、React + TypeScript + Tailwind v4 + React Flow + NiiVue 技术栈。
   - **明确不引入**参考平台中的 Java/MySQL/Vue 异构栈、多机未鉴权回调、无 TURN 穿透的 WebRTC 视频通话与高显存本地 LLM 常驻进程（将其列入 `v2.0` 外部可插拔服务规划），避免破坏已有稳定性与个人交付可控性。
2. **数据模型向后兼容扩充（8 张核心表 + 11 张增量业务表 = 19 张表）**：
   - 第 1 周 `0001_initial_schema.py` 的 8 张核心表结构与主键语义保持不动；
   - 通过两批向后兼容的 Alembic 迁移（`0002`、`0003`）引入 4 大业务域扩展：
     - **组织、患者与临床档案域**：`projects`（默认 `SHARED`，支持按需 `PRIVATE`）、`project_members`、`patients`（脱敏患者档案，严禁明文 PHI）、`clinical_categories`（临床部位/病种分类字典）、`clinical_records`（临床申请单、结构化评估/伤情分级、临床结论与规则参考建议持久化、支持导出 `.docx` 与离线 HTML 报告）；
     - **质控审阅与协同讨论域**：`review_tasks`、`review_comments`（含缺陷分类、严重度与切片 RAS 坐标，强制执行 SoD 制审分离）、`consultation_messages`（按病例/项目/群组的图文协同会诊流，采用 PG 持久化 + 3 s 轮询）；
     - **批量作业与平台治理域**：`batches`（同 SOP 批量跑批）、`notifications`（站内通知）、`system_settings`（参数字典）；
     - 现有表轻量增量列：`users` 扩展 4 角色层级 RBAC（`ADMIN / RESEARCHER / REVIEWER / CLINICIAN`）及个人资料字段；`volumes` 增项目/患者/分类/优先级/标签关联与 `PENDING_DEID_REVIEW` 状态；`pipeline_templates` 增 `description`/`is_active`/`tags`；`pipeline_runs` 增可空 `batch_id` 与 `review_status`。
3. **导航与临床工作台重构**：
   - 从单一顶部导航栏升级为**常驻左侧分组导航栏（支持折叠）+ 顶部全局栏（科室/项目切换器 + 站内通知铃铛 + 个人中心）**；
   - 首页升级为**角色化临床工作台与 ECharts 统计看板**；
   - `RunDetailPage` / 病例诊疗页升级为**临床一体化核验与评估工作台**（左侧/中部深炭灰 NiiVue 2D/3D 阅片，右侧整合几何指标、结构化临床评估/规则建议、质控批注与病例协同讨论）。
4. **补全全套软件工程文档**：
   - 同步交付 `README.md`、`docs/srs.md`（v2.0）、`docs/architecture.md`（v3.0）、`docs/api-contract.md`、`docs/ui-ux-design-spec.md`、`docs/test-plan.md`、`docs/deployment-and-ops.md`、`docs/domain-glossary.md`、`docs/defense-qa.md` 及完整 `ADR-001~006`。

## 影响范围与兼容保障

- **零破坏第 1~3 周成果**：`0001_initial_schema.py` 不可修改；不传 `project_id` 时自动归入预置 `default (SHARED)` 项目；Week 1–3 全部 `pytest`（`engine/tests` 21 项 + `backend/tests` 20 项）与前端构建必须保持全绿。
- **`engine/` 保持纯净**：所有新增业务实体全部收敛在 `backend/`，绝不反向污染 `medrecon-engine`。
- **分期迭代交付**：先完成 `v1.0-Core` 收尾（取消/重跑、GT 对比、血缘、离线报告、DICOM 脱敏、审计与用户管理），再分阶段落地 `v1.0-Full`（Phase A 患者/项目/临床档案与统计看板 → Phase B 质控审阅/会诊讨论/Word 导出/批量/回收站与运维面板），严控每周验收门禁。

---

## 补充修订（2026-12-23 · 定位 A 收束）

> 在完成 Phase 4b 复盘后确认：原规划参考医院辅助诊断平台时引入了部分**与三维重建工具能力错位**的业务元素（如创伤急救 Ⅰ~Ⅴ 级抢救分诊量表、患者“已出院”住院态、全站 1v1 私聊/群聊浮窗、`pgvector` RAG 知识库、公告栏、个人收藏及外部 LLM 诊疗建议）。现正式收束至 **定位 A（影像后处理 / 医工科研团队的可复现三维重建与质控工作台）**：
> 1. 保留已验收的核心底座、4 角色层级 RBAC（`CLINICIAN` 界面定位为「需求发起方」）、项目白名单隔离、委托单与两道质控门禁；
> 2. 将 `clinical_rule_engine.py` 的 `trauma_triage` 急救分诊重构为基于真实影像/网格/脱敏/评测指标的 **`recon_qc_precheck`（交付质控预检）+ `benchmark_protocol`（科研复现预检）**；
> 3. 将 `patients.care_status` 的展示语义收束为「处理中 / 已完成 / 已归档」（保留数据库枚举 `ACTIVE / COMPLETED / DISCHARGED` 兼容历史数据，零新迁移）；
> 4. 延后全站 IM 私聊浮窗、LLM 诊疗方案、`pgvector` RAG、公告栏、收藏与模型库等 v2.0 外围项，集中资源推进 Phase B 门禁一/二、生产 Compose/Nginx 与 CI。
