# MedRecon Studio — 接口契约与外部插件扩展规范（v3.3 · `v1.0-release`）

> 本文档定义 `MedRecon Studio` v3.3（`v1.0-release`）的全业务域 REST API 契约、权限与白名单校验规则、统一错误码字典、轮询策略及外部 AI 适配接口规范。具体字段级 Schema 以 FastAPI 自动生成的 `/openapi.json` 为唯一事实源（前端通过 `npm run gen:api` 自动同步至 `frontend/src/api/schema.d.ts`，禁止手写重复类型）。

---

## 1. 全局协议约定

1. **基础路径**：所有业务接口统一挂载于 `/api/v1` 前缀下，采用小写 `kebab-case` 资源路径。
2. **身份认证**：
   - 请求头统一使用 `Authorization: Bearer <jwt>`（前端所有文件下载均经 `fetch` 携带 Bearer 头后转 Blob URL 交给 NiiVue 或触发下载，绝不把 Token 拼入 URL 查询串）；
   - 免登录白名单**仅限** `POST /api/v1/auth/login` 与 `GET /api/v1/healthz`；
   - `get_current_user` 每次请求查库核验 `user.is_active == True` 并取最新 `user.role`。
3. **项目白名单隔离守卫**：
   - 凡涉及 `project_id` 或归属某项目的资源（`patients`、`volumes`、`clinical_records`、`pipeline_runs`、`artifacts`、`evaluations`、`review_tasks`、`consultation_messages`、`batches`），后端统一调用 `ensure_project_access(db, user, project_id)`：
     - `project.visibility == "SHARED"` 或 `user.role == "ADMIN"` → 放行；
     - `project.visibility == "PRIVATE"` → 校验 `(project_id, user.id)` 存在于 `project_members`，否则列表自动过滤隐藏、直连返回 `403 PROJECT_ACCESS_DENIED` 并写审计日志。
4. **分页与排序**：所有列表接口统一接收 `?page=1&size=20`（`size <= 100`），默认按 `created_at DESC` 倒序，返回：
   ```json
   { "items": [...], "total": 42, "page": 1, "size": 20 }
   ```
5. **统一错误响应**：
   ```json
   { "code": "EMPTY_MASK", "message": "分割结果为空，请调整阈值或过滤参数", "detail": {} }
   ```
6. **前端分级轮询约定（ADR-005）**：
   - 非终态 `GET /runs/{id}`：每 `1 s` 轮询，进入 `SUCCEEDED / FAILED / CANCELLED` 自动停止；
   - 打开中的病例协同会诊 `GET /consultations/messages`：每 `3 s` 增量轮询（传 `after_id`）；
   - 顶栏站内通知未读数 `GET /notifications/unread-count`：每 `30 s` 轮询（标签页切后台暂停）。

---

## 2. 全业务域端点清单

状态标记：`✅ 已落地（v1.0-release）`、`v2.0 延后`（本期不实施）。

### 2.1 认证、账户安全与用户管理
| 方法与路径 | 状态 | 允许角色 | 说明 |
| :--- | :---: | :--- | :--- |
| `POST /auth/login` | ✅ | 公开 | 用户名密码登录，返回 JWT + `UserOut`（W4b 补 5 分钟 5 次失败限流 `429`） |
| `GET /auth/me` | ✅ | 全员 | 获取当前用户信息与角色 |
| `PATCH /auth/me` | v2.0 延后 | 全员 | 原规划昵称/科室/头像编辑，已随精简去掉独立个人中心 |
| `POST /auth/change-password` | ✅ | 全员 | 校验旧密码后自主改密（Argon2id + 刷新 `token_valid_after` 使历史会话失效） |
| `POST /auth/logout-all` | ✅ | 全员 | 更新本人 `token_valid_after`，即时注销全部已签发会话 |
| `GET /users` | ✅ | `ADMIN` | 分页与按用户名/角色/状态检索用户 |
| `POST /users` | ✅ | `ADMIN` | 新建用户（支持 4 角色：`ADMIN/RESEARCHER/REVIEWER/CLINICIAN`） |
| `POST /users/import-csv` | v2.0 延后 | `ADMIN` | 原规划 CSV 批量导入，已随定位 A 收束移至 v2.0 可选 |
| `PATCH /users/{id}` | ✅ | `ADMIN` | 修改角色、启停账号（即时生效）、修改资料 |
| `POST /users/{id}/reset-password` | ✅ | `ADMIN` | 管理员重置用户密码并记审计 |
| `POST /users/{id}/force-logout` | ✅ | `ADMIN` | 管理员强制踢出异常账号（刷新 `token_valid_after`） |

### 2.2 角色化工作台、统计看板与站内通知
| 方法与路径 | 状态 | 允许角色 | 说明 |
| :--- | :---: | :--- | :--- |
| `GET /dashboard/summary` | ✅ | 全员 | 按角色与可选 `project_id` 返回待办清单（含加急 `SLA 超时` 标识）与核心 KPI 卡（SQL 聚合） |
| `GET /dashboard/analytics` | ✅ | 全员 | ECharts 2×2 统计数据：分类分布、近 7/30 天趋势、质控通过率与缺陷分布、缓存命中率与耗时节省（SQL 聚合） |
| `GET /notifications` | ✅ | 全员 | 分页查看本人站内通知（支持 `?unread_only=true`） |
| `GET /notifications/unread-count` | ✅ | 全员 | 顶栏铃铛 30 s 轻量轮询未读数 |
| `POST /notifications/{id}/read` | ✅ | 全员 | 单条标已读 |
| `POST /notifications/read-all` | ✅ | 全员 | 全部标已读 |

### 2.3 科室/专病项目与成员白名单
| 方法与路径 | 状态 | 允许角色 | 说明 |
| :--- | :---: | :--- | :--- |
| `GET /projects` | ✅ | 全员 | 返回当前用户可见项目列表（含预置 `default SHARED` 与本人加入的 `PRIVATE` 项目） |
| `POST /projects` | ✅ | `ADMIN` | 新建科室/专病项目（默认 `visibility="SHARED"`，可选 `"PRIVATE"`） |
| `PATCH /projects/{id}` | ✅ | `ADMIN` | 编辑项目名称、科室、说明与可见性切换 |
| `GET /projects/{id}/members` | ✅ | `ADMIN` | 查看私有项目白名单成员 |
| `POST /projects/{id}/members` | ✅ | `ADMIN` | 批量添加白名单成员 |
| `DELETE /projects/{id}/members/{user_id}` | ✅ | `ADMIN` | 移除白名单成员并记审计 |

### 2.4 脱敏患者、临床分类字典与临床申请/病历
| 方法与路径 | 状态 | 允许角色 | 说明 |
| :--- | :---: | :--- | :--- |
| `GET /patients` | ✅ | 全员 | 按 `project_id`、`care_status`（展示：处理中/已完成/已归档，兼容 `DISCHARGED` 枚举）、关键词分页检索脱敏受试者 |
| `POST /patients` | ✅ | 全员 | 创建脱敏受试者档案（正则拦截常见 15/18 位身份证号与 11 位手机号格式；姓名/住址须人工遵守脱敏规范） |
| `GET/PATCH/DELETE /patients/{id}` | ✅ | 全员读；`ADMIN`/创建人写删 | 详情（含关联病例与临床记录）、编辑、软删除 |
| `GET /clinical-categories` | ✅ | 全员 | 查询临床分类字典（默认仅 `is_active=true`，支持 `include_inactive`） |
| `POST/PATCH /clinical-categories` | ✅ | `ADMIN` | 维护部位/病种分类字典与排序/启停 |
| `GET /clinical-records` | ✅ | 全员 | 按 `project_id`、`patient_id`、`category_id`、`status`、`priority` 分页检索临床申请单与病历 |
| `POST /clinical-records` | ✅ | 全员 | 发起临床重建申请单（默认状态 `REQUESTED`，绑定 `volume_id` 时同步更新状态） |
| `GET /clinical-records/{id}` | ✅ | 全员 | 临床记录聚合详情（关联患者、影像、主 Run、评估表单、规则建议、最新审阅与讨论计数） |
| `PATCH /clinical-records/{id}` | ✅ | `ADMIN/RESEARCHER/REVIEWER/CLINICIAN` | 更新临床评估 `clinical_assessment`、`findings_markdown`、绑定 `volume_id`/`primary_run_id`（已加状态跃迁守卫，禁止直设 `APPROVED`） |
| `POST /clinical-records/{id}/generate-plan` | ✅ | `ADMIN/RESEARCHER/REVIEWER/CLINICIAN` | 执行**离线确定性重建质控预检**（`scale_type: "recon_qc_precheck" \| "benchmark_protocol"`），基于真实 `spatial_meta`、`deid_report`、`node_executions.metrics` 与 `EvaluationComparison` 计数返回 `PASS/WARN/BLOCK` 或 `READY/PARTIAL/INCOMPLETE` 并持久化至 `reference_plan`（历史 `trauma_triage` 记录自动规范至 `recon_qc_precheck`；不再启用外部 LLM 诊疗方案） |

### 2.5 病例影像、GT 与门禁一（脱敏复核放行）
| 方法与路径 | 状态 | 允许角色 | 说明 |
| :--- | :---: | :--- | :--- |
| `GET /volumes` | ✅ | 全员 | 分页列表（支持 `?project_id=`、`?status=`、`?priority=`、关键词过滤与项目白名单守卫） |
| `POST /volumes` | ✅ | `ADMIN/RESEARCHER` | 流式上传 `.nrrd`/`.nii(.gz)`/DICOM `.zip`（单文件可选附 `gt_file`；不传 `project_id` 归入默认 `default`） |
| `GET /volumes/{id}` | ✅ | 全员 | 病例详情（含 `spatial_meta`、`deid_report`、`raw`/`gt`/`deid_dicom` artifact ID） |
| `POST /volumes/{id}/ground-truth` | ✅ | `ADMIN/RESEARCHER` | 绑定或替换未被引用的 GT 掩码（已被评测引用返 `409 GT_IN_USE`） |
| `POST /volumes/{id}/approve-deid` | ✅ | `ADMIN/RESEARCHER` | **门禁一**：技师核验 DICOM `deid_report` 后放行（`PENDING_DEID_REVIEW → READY`），同步推进关联委托单 |
| `POST /volumes/{id}/reject-deid` | ✅ | `ADMIN/RESEARCHER` | 门禁一拒绝放行（`PENDING_DEID_REVIEW → REJECTED`，必填原因并通知申请方） |
| `DELETE /volumes/{id}` | ✅ | `ADMIN` / 本人创建 | 软删除进回收站（存在非终态关联 Run 返 `409`） |

### 2.6 算子目录、SOP 模板、重建运行与批量跑批
| 方法与路径 | 状态 | 允许角色 | 说明 |
| :--- | :---: | :--- | :--- |
| `GET /operators` | ✅ | 全员 | 返回全部已注册算子、端口类型与带中文/单位的 Pydantic JSON Schema |
| `GET /templates` | ✅ | 全员 | 列表（默认仅 `is_active=true`，支持 `?include_inactive=true`） |
| `POST /templates` | ✅ | `ADMIN/RESEARCHER` | 校验 DAG 并按递增版本号发布不可变模板（支持导入 JSON） |
| `PATCH /templates/{id}` | ✅ | `ADMIN/RESEARCHER` | 仅允许修改 `name`/`description`/`is_active`/`tags`（**严禁修改已发布 `dag_definition`**） |
| `GET /templates/{key}/versions` | ✅ | 全员 | 查询模板全部历史版本 |
| `POST /runs` | ✅ | `ADMIN/RESEARCHER` | 校验目标 Volume `READY`（未放行 DICOM 返 `409 DEID_REVIEW_REQUIRED`）与 DAG 后冻结 `dag_snapshot` 异步提交（`202`） |
| `GET /runs` | ✅ | 全员 | 分页列表（支持 `project_id`、`volume_id`、`status`、`batch_id`、`review_status` 筛选） |
| `GET /runs/{id}` | ✅ | 全员 | 1 s 轮询主接口（返回节点进度/缓存、节点产物与顶层 `run_artifacts`，含 30 s 节流对账） |
| `POST /runs/{id}/cancel` | ✅ | `ADMIN/RESEARCHER` | PG 单源取消（无活跃节点直变 `CANCELLED`，否则置 `CANCELLING` 并投递 `advance_run`） |
| `POST /runs/{id}/rerun` | ✅ | `ADMIN/RESEARCHER` | 基于同 `dag_snapshot` 新建 Run（`parent_run_id` 指向原 Run，前序自动缓存命中） |
| `GET /runs/{id}/lineage` | ✅ | 全员 | 组装并返回该 Run 的完整有向血缘图（含 `cache_source_node_id` 跨 Run 复用标记） |
| `DELETE /runs/{id}` | ✅ | `ADMIN` / 本人创建 | 软删除进回收站（非终态返 `409`） |
| `GET/POST /batches` & `GET /batches/{id}` | ✅ | `ADMIN/RESEARCHER`（全员可读） | 选 1 模板 × 多病例一键发起批量任务，查看批次汇总进度与失败清单；`POST /batches/{id}/rerun-failed` 重跑失败项 |

### 2.7 产物、评测对比、截图与双格式报告
| 方法与路径 | 状态 | 允许角色 | 说明 |
| :--- | :---: | :--- | :--- |
| `GET /artifacts/{id}` | ✅ | 全员 | 查询产物元数据 |
| `GET /artifacts/{id}/file` | ✅ | 全员（守项目白名单与角色限制） | 鉴权流式下载；下载 `MESH_STL`/`REPORT_HTML`/`REPORT_DOCX`/`DICOM_ZIP` 自动写 `audit_logs (EXPORT_*)` |
| `GET /artifacts/{id}/preview` | ✅ | 全员 | 鉴权流式返回 ≤256³ 降采样预览图（不计审计） |
| `POST /runs/{id}/screenshots` | ✅ | `ADMIN/RESEARCHER/REVIEWER` | 上传 NiiVue 画布 PNG 截图为 `SCREENSHOT_PNG` artifact |
| `GET/POST /evaluations` & `GET /evaluations/{id}` | ✅ | `ADMIN/RESEARCHER` 建；全员查 | 同病例双掩码/双网格异步 3D 量化对比（Dice/IoU/体积差/面积差） |
| `GET /evaluations/export.csv` | ✅ | 全员 | 按 `project_id`/`volume_id` 导出 UTF-8 BOM CSV 对比汇总表（记导出审计） |
| `POST /runs/{id}/report` | ✅ | 全员（授权项目内） | 同步生成自包含离线 HTML（`format="html"`）或 Word `.docx`（`format="docx"`）报告（自动汇总脱敏摘要、质控预检、SOP 参数、几何/对比指标、截图与最新审阅签核结论） |

### 2.8 门禁二（临床质控审阅）与病例协同会诊
| 方法与路径 | 状态 | 允许角色 | 说明 |
| :--- | :---: | :--- | :--- |
| `GET /reviews` | ✅ | 全员 | 质控审阅台账（支持 `?status=`、`?assignee_id=me`、`?project_id=`） |
| `POST /reviews` | ✅ | `ADMIN/RESEARCHER` | 对 `SUCCEEDED` Run 发起提审并指派 `REVIEWER`（自动递增 `round_no` 并推站内通知） |
| `GET /reviews/{id}` | ✅ | 全员 | 审阅详情（含 Run、关联临床记录、全部缺陷批注与历史轮次） |
| `POST /reviews/{id}/comments` | ✅ | `ADMIN/REVIEWER` | 添加结构化缺陷批注（`defect_type`、`severity`、`ras_coords`、`content`、可选截图） |
| `POST /reviews/{id}/decide` | ✅ | `ADMIN/REVIEWER` | 提交审阅决定：`APPROVED`（签收定稿，**强制校验 SoD：`current_user.id != run.triggered_by`**，除非 `ADMIN`）或 `REWORK_REQUIRED`（打回返工，必填 `decision_note`） |
| `POST /reviews/{id}/transfer` | ✅ | `ADMIN` / 原指派 `REVIEWER` | 将待审阅单转派/移交给另一位启用中的 `REVIEWER` 并推送站内通知 |
| `GET /consultations/messages` | ✅ | 全员 | 按 `scope_type`（`RECORD/PROJECT`）、`scope_id`、`after_id` 增量拉取病例/项目质控讨论消息（3 s 轮询；强校验项目白名单） |
| `POST /consultations/messages` | ✅ | 全员 | 发送病例/项目质控讨论文本、引用快照或截图附件（强校验项目白名单与反明文 PHI 正则） |

> 注：原规划中的 `/consultations/contacts`、`/consultations/conversations`（群聊/1v1 私聊通讯录）、`/consultations/messages/{id}/recall`（2 分钟撤回）、`/consultations/mark-read` 及二维码 `/share-link` 已随 **定位 A 收束**移至 v2.0 可选扩展，不再纳入本期接口范围。

### 2.9 回收站、审计台账、系统配置与运维监控
| 方法与路径 | 状态 | 允许角色 | 说明 |
| :--- | :---: | :--- | :--- |
| `GET /recycle-bin` | ✅ | `ADMIN/RESEARCHER` | 统一查看已软删除病例、患者、临床记录与 Run（技师仅见本人创建） |
| `POST /recycle-bin/{resource_type}/{id}/restore` | ✅ | `ADMIN/RESEARCHER` | 恢复软删除记录（校验唯一索引不冲突） |
| `GET /audit-logs` | ✅ | `ADMIN` | 全局审计日志与导出台账（支持 `?action_prefix=EXPORT_`、`?user_id=`、时间范围筛选） |
| `GET/PATCH /settings` | ✅ | 全员读公开字典；`ADMIN` 写 | 维护系统参数字典（窗宽窗位预设、医院/科室抬头、动态 `urgent_sla_hours`） |
| `GET /healthz` | ✅ | 公开 | 探测 PostgreSQL、Redis 与 `STORAGE_ROOT` 可写性 |
| `GET /ops/overview` | ✅ | `ADMIN` | 只读运维看板数据：组件健康、Redis `LLEN q_default / q_compute` 队列深度、近 24h 失败任务清单与存储目录已用空间（不返回连接串/密钥） |
| `POST /ops/backup-record` | v2.0 延后 | `ADMIN` | 原规划备份状态回写登记接口，本期未实施 |

### 2.10 v2.0 可选扩展端点（已移出本期主线，暂不实施）
> 以下端点原属 Phase C 医院门户扩展规划（个人偏好/收藏/登录记录、三维模型资产库、AI 模型插件卡、`pgvector` RAG 知识库、科室公告栏、专科急诊评估量表库），随 2026-12-23 **定位 A 收束**移出本期范围，仅保留接口语义参考。
| 方法与路径 | 状态 | 允许角色 | 说明 |
| :--- | :---: | :--- | :--- |
| `GET/PATCH /auth/me/preferences` | v2.0 延后 | 全员 | 读写本人阅片偏好（默认窗宽窗位、掩码配色、通知开关） |
| `GET /auth/me/login-history` | v2.0 延后 | 全员 | 本人近期登录时间、IP 与失败记录（复用 `audit_logs`） |
| `GET/POST/DELETE /favorites` | v2.0 延后 | 全员 | 星标收藏管理（病例 / SOP 模板） |
| `GET/POST/PATCH /model-library` | v2.0 延后 | 全员读；`ADMIN/RESEARCHER` 写 | 三维模型资产库 / 标准解剖样例库归档与 3D 预览 |
| `GET/POST/PATCH /ai-models` & `GET /ai-models/{id}/health` | v2.0 延后 | 全员读；`ADMIN` 写 | ONNX / 外部 AI 推理模型卡管理与探针状态 |
| `GET/POST /knowledge-docs` & `POST /knowledge-docs/search` | v2.0 延后 | 全员读/检；`ADMIN/RESEARCHER` 写 | 临床知识库指南管理与可选 `pgvector` RAG 检索 |
| `GET/POST/PATCH /announcements` | v2.0 延后 | 全员读；`ADMIN` 写 | 科室公告栏管理与工作台展示 |
| `GET/POST /assessment-scales` | v2.0 延后 | 全员读；`ADMIN` 写 | 专科临床评估量表模板（如创伤 Ⅰ~Ⅴ 级、胸部术前评估） |

---

## 3. 统一业务错误码字典

| HTTP 状态 | `code` | 典型触发场景与前端引导建议 |
| :-: | :--- | :--- |
| `400` | `DAG_CYCLE_DETECTED` / `DAG_INVALID_PORT` / `DAG_INVALID_PARAMS` | 流程存在环、端口类型不匹配、缺少必填入边或参数越界 |
| `400` | `INVALID_UPLOAD` / `ZIP_BOMB_DETECTED` / `ZIP_SLIP_DETECTED` | 文件格式不支持、压缩包解压超限或含非法穿越路径 |
| `400` | `INVALID_EVALUATION_PAIR` | 对比产物不属于同一病例或类型不一致 |
| `400` | `PHI_INPUT_REJECTED` | 患者匿名表单检测到疑似真实身份证号/手机号 |
| `401` | `UNAUTHORIZED` / `ACCOUNT_DISABLED` | 未登录、Token 过期或管理员已停用该账号 |
| `403` | `FORBIDDEN` / `PROJECT_ACCESS_DENIED` | 角色权限不足，或无权访问 `PRIVATE` 私有项目 |
| `403/409` | `SOD_VIOLATION` | 违反制审分离规则：重建任务触发者不得自行签收通过 |
| `409` | `VOLUME_NOT_READY` / `DEID_REVIEW_REQUIRED` | 病例尚未入库完成，或 DICOM 尚未通过门禁一脱敏放行 |
| `409` | `CONFLICT_ACTIVE_RUN` / `GT_IN_USE` / `RUN_NOT_TERMINAL` | 病例存在运行中任务禁止删除、GT 已被评测引用禁止覆盖、非终态 Run 不可删除 |
| `413` | `CONTENT_TOO_LARGE` | 上传文件超过 `512 MB` 上限 |
| `429` | `LOGIN_RATE_LIMITED` | 连续登录失败触发临时锁定 |
| 算子 `FAILED` | `EMPTY_MASK` / `MESH_TOO_DENSE` / `VOLUME_TOO_LARGE` | 阈值无前景 / 雪花噪声超 500 万面 / 重采样超 2.5 亿体素（节点详情展示调参指引） |

---

## 4. 算子插件与外部 AI 服务适配契约（v2.0 扩展预留）

1. **本地插件算子（`medrecon-engine`）**：任何新算法（包括轻量 ONNX 分割）继承 `BaseOperator` 并通过 `@register_operator` 注册，即可自动出现在 `GET /api/v1/operators` 与前端 React Flow 面板。
2. **外部 AI / LLM 微服务适配器（`ExternalAIServiceAdapter`）**：未来如需对接外部 GPU 推理节点（如 2D 创伤检测/分类、3D SwinUNETR、本地医疗 LLM），统一约定：
   - 服务基地址与内网共享密钥经 `.env` 注入（如 `EXT_AI_BASE_URL`、`EXT_AI_API_KEY`），严禁硬编码；
   - 请求头携带 `X-API-Key` 与 `X-Request-Id`；大体积影像通过共享卷相对路径或临时授权流传递，不跨进程裸传绝对宿主机路径；
   - 必须提供 `GET /health` 探针与超时降级策略（外部 LLM 不可用时，自动回退至内置 `clinical_rule_engine` 规则参考建议，保证主业务不断链）。
