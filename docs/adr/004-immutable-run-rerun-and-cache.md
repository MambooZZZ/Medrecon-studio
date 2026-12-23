# ADR-004：状态机单向演进（重试即重跑）与节点级内容寻址缓存

- **状态**：已实施并验收（第 2~3 周真实缓存命中实测通过）
- **日期**：2026-12-20（补录归档：2026-12-21）
- **关联文档**：[docs/architecture.md](../architecture.md) §4.4

## 背景

在三维重建与临床返工场景中，技师经常需要微调后序参数（例如只修改 `mesh.smooth.iterations` 或抽稀面数）或处理偶发失败节点。如果允许在原 `PipelineRun` 上原地把失败节点从 `FAILED` 回退为 `QUEUED`，会破坏下游 `SKIPPED` 节点的终态语义，也会篡改历史执行记录与临床审阅轨迹，违背医疗平台“可追溯、不可篡改”的原则。

## 决策

1. **状态机只前进不回退**：节点终态为 `SUCCEEDED / FAILED / CANCELLED / SKIPPED`，Run 终态为 `SUCCEEDED / FAILED / CANCELLED`，任何终态不可逆转。
2. **重试/返工 = 基于同快照新建 Run**：调用 `POST /runs/{id}/rerun`（或在工作台“载入改参再跑”）时，基于原 `dag_snapshot`（或微调后的新快照）新建一条 `PipelineRun` 并用 `parent_run_id` 关联原 Run，完整保留每一轮实验与返工历史。
3. **节点级内容寻址缓存**：
   - 指纹公式：`cache_key = SHA256(operator_id ‖ operator_version ‖ canonical_json(pydantic_params) ‖ sorted("port:artifact_sha256"))`。
   - 命中条件：存在未软删除 Run/Volume 下 `status="SUCCEEDED"` 的同 `cache_key` 节点，且其全部产出文件与预览文件均物理存在。
   - 命中动作：在当前 Run 下克隆逻辑 `artifacts` 记录（复用只读物理文件），标记 `cache_hit=True, duration_ms=0`，记录根计算来源 `cache_source_node_id`。
4. **版本红线与软删除保护**：算子行为或默认参数变更必须升级 `BaseOperator.version`；v1 仅软删除、不做物理文件 GC，杜绝共享缓存文件被误删。

## 实测证据

均基于真实 `CT-chest.nrrd` 骨骼模板（首次全量运行 `56.70 s`），仅修改下游 `smooth_1.iterations` 触发二次运行，7/9 上游节点全部 `cache_hit=True, duration_ms=0`：

1. **第 2 周 Docker 双队列 API 端到端实测**（`smooth_1.iterations`：`10 → 15`）：总耗时由 **`56.70 s` 缩短至 `7.27 s`**；
2. **第 3 周前端工作台“载入改参再跑”浏览器实测**（`smooth_1.iterations`：`10 → 18`，增加 3 轮平滑迭代）：总耗时由 **`56.70 s` 缩短至 `8.20 s`**，最终 `export_1.mesh` 表面积由 `2178.3 cm²` 降至 `1927.6 cm²`。
