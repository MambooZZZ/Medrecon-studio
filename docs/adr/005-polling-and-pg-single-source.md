# ADR-005：采用 PostgreSQL 单源状态与前端轻量轮询替代 WebSocket / Redis 业务状态

- **状态**：已实施并验收（第 2~3 周实测通过）
- **日期**：2026-12-20（补录归档：2026-12-21）
- **关联文档**：[docs/architecture.md](../architecture.md) §1、§4.4、§4.5

## 背景

在异步重建监控、任务取消、以及 v3.0 新增的站内通知和病例协同讨论中，常见技术选型是引入 WebSocket + Redis Pub/Sub / Streams 与 Redis 取消标记键。但引入多状态源会带来三大分布式隐患：
1. PostgreSQL 与 Redis 双写不一致、Redis 重启丢失取消信号；
2. WebSocket 建立连接前缓存命中事件已推送完毕导致丢状态，以及断网重连补发复杂度高；
3. 浏览器原生 WebSocket 不支持自定义 `Authorization` 请求头，需额外设计短期 `ws-ticket` 与 Nginx 长连接代理调优。

## 决策

1. **PostgreSQL 是全系统唯一业务状态真源**：所有运行状态、取消过渡态（`CANCELLING`）、审阅流转、站内通知与病例讨论消息全部持久化在 PostgreSQL 中。
2. **严格限制 Redis 职责**：Redis 仅作为 Celery Broker 以及 1 个无状态防抖节流键 `reconcile:throttle:{run_id}`（`NX EX 30`）；严禁新增业务状态键。
3. **前端按场景分级轮询（TanStack Query）**：
   - 非终态重建 Run 详情页：每 `1 s` 轮询 `GET /runs/{id}`，进入终态后自动停询；
   - 病例协同讨论面板打开时：每 `3 s` 轮询新消息（参考临床会诊常规交互延迟）；
   - 顶部站内通知未读计数：每 `30 s` 轮询（页面切后台自动暂停）。
4. **算子协作式取消**：`WorkerExecutionContext.check_cancelled()` 以 `≥ 2 s` 节流主键查询 `pipeline_runs.status`（PG 主键索引查询 `< 0.3 ms`），发现 `CANCELLING` 即中止。

## 后果

- 页面刷新、跨端切换或短暂断网后 100% 自动恢复最新状态，零丢事件；
- 若 v2.0 院内演进阶段确实需要实时音视频会诊（WebRTC），届时再按独立信令模块引入 WebSocket 与自建 coturn（STUN/TURN），不污染当前核心状态机。
