# ADR-001：采用 Redis + Celery 双队列（控制面与计算面隔离）异步架构

- **状态**：已实施并验收（第 2 周真实 Docker 双 Worker 端到端通过）
- **日期**：2026-12-20（补录归档：2026-12-21）
- **关联文档**：[docs/architecture.md](../architecture.md) §2、§4.4

## 背景

CT 影像标准化入库、三维重建（Marching Cubes / Taubin 平滑 / 抽稀）与 3D 量化评测单次耗时从数秒到数分钟不等，属于典型的 CPU 与内存密集型任务；而 DAG 拓扑推进（`advance_run`）属于毫秒级数据库事务调度。如果将计算同步放在 FastAPI 请求线程中，会导致 HTTP 超时与接口阻塞；如果将所有任务塞入单一队列，满载的计算任务会饿死控制面调度。

## 决策

1. **采用双队列物理隔离**：
   - `q_default`（控制面，并发 `2~4`）：专责执行 `advance_run` 节点推进与状态收敛，耗时 `< 50 ms`。
   - `q_compute`（计算面，固定并发 `-c 1`，支持 `docker compose up --scale worker_compute=N` 横向扩展）：承载入库脱敏转换、全部 `medrecon-engine` 影像算子与异步量化对比评测。
2. **放弃 4 队列细拆、Celery Beat 与 Flower**：降低路由与运维复杂度；超时对账通过三点触发（`advance_run` 自身、API 启动 lifespan、`GET /runs/{id}` 30 s 节流键）实现无 Beat 自愈；队列深度直接通过轻量 Redis `LLEN` 暴露给管理员运维看板。
3. **Worker 容器化与资源护栏**：Worker 统一运行在 Linux/WSL2 容器内（非 root `appuser`），避免 Windows 原生 Celery `solo` 池无法执行 `task_time_limit` 硬超时的问题；统一限制 `OMP_NUM_THREADS=2`、`OPENBLAS_NUM_THREADS=2`、`MKL_NUM_THREADS=2` 与 `worker_max_tasks_per_child=20` 防内存膨胀。

## 后果与实测证据

- **正向收益**：控制面与计算面彻底隔离；第 2 周实测 `CT-chest.nrrd` 双分支骨骼重建全量 `56.70 s`，改参缓存复用 `7.27 s`，API 响应始终保持毫秒级。
- **并发教训与固化规范**：第 2 周双 Worker 真实并发中捕获 PostgreSQL 死锁，现已全局固化**统一行锁顺序：所有事务必须先锁 `pipeline_runs`，再锁 `node_executions`**。
