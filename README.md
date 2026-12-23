# MedRecon Studio — 可复现 CT 三维重建与质控工作台

> 面向 **影像后处理技师、医工科研团队与医学教学协作（定位 A）** 的可复现、可审计 CT 三维重建与质控工作台。围绕 **委托建档 → 脱敏入库与自动质检 → SOP 可视化 DAG 编排与节点缓存 → 2D/3D 同坐标核验与离线质控预检 → 返工留痕与签收定稿（Phase B）→ 离线 HTML 报告交付、血缘追溯与项目隔离** 形成工程闭环。

> [!NOTE]
> **使用边界声明**：本系统定位于影像后处理质控、科研复现、医学教学与择期术前规划参考，**不构成**经 NMPA / FDA 注册批准的临床诊断或急诊决策医疗器械软件（SaMD）；不提供创伤急救分诊或临床治疗方案。所有模型与指标在人体相关场景使用前均须经具备资质的人员结合原始 CT 核验。

---

## 当前完成状态（Tag: `week4b-clinical-phase-a` + 定位 A 收束）

- **已落地（13 张业务表 / 15 个前端页面）**：
  - 独立算子内核 `medrecon-engine`（9 个经典算子 + 2 套分支汇合预设 + 离线 CLI + 黄金球体与 `SPACE=RAS` STL 交叉验证）；
  - 双队列异步调度（`q_default` 控制面 / `q_compute` 计算面）、节点级内容寻址缓存、协作式取消、同快照重跑、`RUNNING` 超时对账与二次锁防僵尸写；
  - DICOM PS3.15 脱敏与零明文 `deid_report` / `dicom_deid.zip`、GT 3D Dice/IoU 量化对比、产物血缘图、截图存档与离线自包含 HTML 报告（含水印）；
  - 4 角色层级 RBAC（管理员 / 重建技师 / 质控审阅员 / 需求发起方）、项目空间白名单隔离（默认 `SHARED`、按需 `PRIVATE`）、Redis 登录防爆破限流、审计日志；
  - 脱敏受试者档案、部位与重建分类字典、重建委托单与**离线质控预检引擎（`recon_qc_precheck` / `benchmark_protocol`）**、角色工作台与 2×2 ECharts 统计看板。
- **Phase B 待落地（`0003` 迁移，目标 19 张表）**：门禁一 DICOM 脱敏复核放行（`PENDING_DEID_REVIEW`）、门禁二 RAS 坐标缺陷批注与制审分离签收（SoD）、病例级质控讨论、同 SOP 批量跑批、Word `.docx` 报告、回收站、站内通知与运维看板；以及生产 `deploy/docker-compose.yml`、Nginx `512m` 与 GitHub Actions CI。
- **已收束移出本期（v2.0 可选扩展）**：创伤急救分诊量表、全局浮窗 1v1 私聊/群聊/语音条/撤回、外部 LLM 诊疗方案通道、`pgvector` RAG 知识库、科室公告栏、个人收藏与独立模型资产库。

---

## 快速启动（开发混合模式）

详细说明与排障见 [docs/deployment-and-ops.md](docs/deployment-and-ops.md)。

```powershell
# 1. 配置环境变量（确保 STORAGE_ROOT 与 docker-compose.dev.yml 挂载目录 ../data/storage 对齐）
Copy-Item .env.example .env

# 2. 启动 PostgreSQL、Redis 与双队列容器化 Worker
docker compose -f deploy/docker-compose.dev.yml up -d --build

# 3. 执行数据库迁移与幂等初始化（用户 / 预置 SOP / 公开 CT 数据）
Set-Location backend; ..\.venv\Scripts\alembic.exe upgrade head; Set-Location ..
.\.venv\Scripts\python.exe scripts/seed_users.py
.\.venv\Scripts\python.exe scripts/seed_presets.py
.\.venv\Scripts\python.exe scripts/seed_datasets.py

# 4. 启动后端 FastAPI (:8000) 与前端 Vite (:5173)
# 终端 A: Set-Location backend; ..\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
# 终端 B: Set-Location frontend; npm run dev
```

---

## 自动化测试

```powershell
# 1. 算子内核与黄金几何单元测试（离线秒级通过）
.\.venv\Scripts\python.exe -m pytest engine/tests -v

# 2. 后端真实 PostgreSQL + Redis 集成测试
.\.venv\Scripts\python.exe -m pytest backend/tests -v

# 3. 前端 OpenAPI 契约同步、类型检查与构建
Set-Location frontend; npm run gen:api; npm run typecheck; npm run build
```

---

## 工程文档索引（`docs/`）

| 文档 | 内容与目标读者 |
| :--- | :--- |
| [docs/srs.md](docs/srs.md) | 软件需求规格说明书（v2.2 · 定位 A 收束版）：核心痛点、4 角色 RBAC、需求边界与延后项 |
| [docs/architecture.md](docs/architecture.md) | 系统架构与数据设计说明书（v3.2 · 定位 A 收束版）：总体分层、13→19 张表路线、调度并发与真实边界 |
| [docs/api-contract.md](docs/api-contract.md) | REST 接口契约、项目白名单守卫、统一错误码字典与 v2.0 算子/外部服务扩展约定 |
| [docs/ui-ux-design-spec.md](docs/ui-ux-design-spec.md) | UI/UX 设计规范：常驻左侧分组导航、明暗分区 Design Token、ECharts 看板、NiiVue 交互与定位 A 文案 |
| [docs/test-plan.md](docs/test-plan.md) | 分层测试方案、已验收质量基线与 Phase B 增量验收矩阵 |
| [docs/deployment-and-ops.md](docs/deployment-and-ops.md) | 开发混合模式部署、配置一致性、未来生产 Compose / Nginx 规划与排障手册 |
| [docs/domain-glossary.md](docs/domain-glossary.md) | 医学影像、三维重建与质控工程术语速查表 |
| [docs/defense-qa.md](docs/defense-qa.md) | 答辩高频追问预案（含取舍反思与代码实测数据）与 5 分钟演示剧本 |
| [docs/ai-workflow-log.md](docs/ai-workflow-log.md) | AI 辅助软件工程全过程开发日志 |
| [docs/adr/](docs/adr/) | 架构决策记录：`ADR-001`（双队列）、`ADR-002`（RAS+ 实测验证）、`ADR-003`（StorageBackend）、`ADR-004`（重跑与缓存）、`ADR-005`（PG 单源与轮询）、`ADR-006`（平台扩展与定位 A 收束补充） |
| [AGENTS.md](AGENTS.md) | AI 协作硬红线与代码分层/坐标/并发/安全规范 |
