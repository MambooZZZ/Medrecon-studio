# MedRecon Studio — 临床影像质控、三维重建与辅助诊疗平台

> 面向医院真实临床协作场景的 CT 影像质控、标准化三维重建与辅助诊疗一体化平台。覆盖 **临床建单 → 影像安全入库与脱敏复核（门禁一）→ SOP 可视化 DAG 重建与节点级缓存 → 2D/3D 同坐标阅片与规则评估 → 质控医师批注签收与返工闭环（门禁二）→ 离线 HTML/Word 报告交付、血缘追溯与合规治理**。

> [!NOTE]
> **临床使用边界**：本系统定位于院内辅助术前规划、临床教学与科研质控协作平台，不替代经 NMPA / FDA 注册批准的临床诊断医疗器械；所有三维模型与参考建议均须经具备资质的医师人工核验签收。
>
> **当前实现进度（v3.1 封版基线）**：已完成至 **阶段 4b（`week4b-clinical-phase-a`）**——数据库已落地 `0001`（8 表）+ `0002`（5 表）共 **13 张表**，覆盖核心三维重建引擎、DICOM 脱敏、离线 HTML 报告、3D 量化对比、4 角色 RBAC、私有项目白名单、脱敏患者/分类字典/临床申请单与规则引擎参考建议、常驻左侧分组导航与 ECharts 看板；**阶段 5a**（`0003` +6 表：门禁一/二质控审阅、浮窗会诊、双通道 LLM、Word `.docx`、批量跑批、回收站、运维）与 **Phase C**（`0004` +5 表）按路线演进，终态规划共 **24 张表**（4 大核心域 19 张 + Phase C 扩展 5 张）。

---

## 核心特性

- **临床全业务闭环（v3.1 规划，当前已落地至阶段 4b）**：4 角色层级 RBAC（管理员 / 影像重建技师 / 质控审阅医师 / 临床申请医师）+ 制审分离（SoD）+ 科室/专病项目白名单隔离（默认共享、按需私有）+ 脱敏患者档案与分类字典 + 临床申请单与规则/双通道 AI 评估持久化 + 全局浮窗病例会诊 + ECharts 临床统计看板 + 回收站与运维概览。
- **两道临床质控门禁**：门禁一为 DICOM PS3.15 规则脱敏与人工复核放行；门禁二为 2D/3D 双屏核验、带 RAS 毫米坐标的结构化缺陷批注、打回返工与签收定稿。
- **零训练门槛、空间精确的独立算子内核（`medrecon-engine`）**：纯 `nibabel + scipy + skimage + trimesh + fast-simplification`，统一 **RAS+ 毫米世界坐标** 与确定性 NIfTI 写出，导出的 `SPACE=RAS` 二进制 STL 已通过黄金球体单测及 **NiiVue 0.46 / 3D Slicer 5.12.4** 交叉验证。
- **高可靠异步双队列与内容寻址缓存**：FastAPI + PostgreSQL（唯一状态真源）+ Redis + Celery 双队列（`q_default` 控制面 / `q_compute` 计算面），支持节点级内容哈希缓存（改后序参数前序节点 `0 ms` 复用）、协作式取消、二次锁防僵尸写与 `--scale worker_compute=2` 横向扩容。
- **一体化浅色医疗壳 + 深炭灰诊断视口**：React 18 + TypeScript + Tailwind CSS v4 + React Flow + `@rjsf/core` 动态参数表单 + NiiVue 0.46 放射学视角 2D/3D 阅片器。

---

## 快速启动（开发混合模式）

详细部署与生产全栈一键启动见 [docs/deployment-and-ops.md](docs/deployment-and-ops.md)。

```powershell
# 1. 配置环境变量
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
| [docs/srs.md](docs/srs.md) | 软件需求规格说明书（v2.1 封版）：4 角色层级 RBAC、12 大业务功能域、状态机、AC 验收标准与分期规划 |
| [docs/architecture.md](docs/architecture.md) | 系统架构与数据设计说明书（v3.1 封版）：总体分层、4 大核心域 19 张表 + Phase C 5 张扩展表（终态 24 张；当前 4b 已落地 13 张）、迁移路线、调度并发与几何约定 |
| [docs/api-contract.md](docs/api-contract.md) | REST 接口契约、项目白名单守卫、统一错误码字典与外部 AI 插件适配规范 |
| [docs/ui-ux-design-spec.md](docs/ui-ux-design-spec.md) | UI/UX 设计规范：常驻左侧分组导航、明暗分区 Design Token、ECharts 看板、NiiVue 交互与全中文文案 |
| [docs/test-plan.md](docs/test-plan.md) | 分层测试方案、Week 1–3 已验收质量基线与 Week 4–6 增量验收矩阵 |
| [docs/deployment-and-ops.md](docs/deployment-and-ops.md) | 开发与生产 Docker Compose 部署、Nginx `512m`、备份清理、扩容演示与排障手册 |
| [docs/domain-glossary.md](docs/domain-glossary.md) | 医学影像、三维重建与临床质控术语速查表 |
| [docs/defense-qa.md](docs/defense-qa.md) | 答辩高频追问预案（10 题）与 5 分钟临床演示剧本 |
| [docs/ai-workflow-log.md](docs/ai-workflow-log.md) | AI 辅助软件工程全过程开发日志 |
| [docs/adr/](docs/adr/) | 架构决策记录：`ADR-001`（双队列）、`ADR-002`（RAS+ 实测验证）、`ADR-003`（StorageBackend）、`ADR-004`（重跑与缓存）、`ADR-005`（PG 单源与轮询）、`ADR-006`（v3.0 成熟医院平台大改） |
| [AGENTS.md](AGENTS.md) | AI 协作硬红线与代码分层/坐标/并发/安全规范 |
