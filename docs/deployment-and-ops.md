# MedRecon Studio — 部署、运维与排障手册（v3.0）

> 本文档覆盖开发混合模式、全栈生产 Docker Compose 一键部署、环境变量清单、扩容演练、日常运维与高频故障排查。

---

## 1. 环境与硬件建议

| 组件 | 推荐配置 | 说明 |
| :--- | :--- | :--- |
| 操作系统 | Windows 11（Docker Desktop + WSL2）或 Ubuntu 22.04/24.04 | Worker 必须运行在 Linux 容器内以支持 Celery `task_time_limit` 硬超时 |
| 内存 | Docker Desktop / WSL2 分配 `≥ 6~8 GB` | 全尺寸 512³ CT 重建峰值约 `1.5~2.5 GB`，Compute Worker 并发锁定 `-c 1` |
| Python / Node | Python `3.12`（宿主机 `.venv`）、Node `20 LTS` | 容器镜像统一 `python:3.12-slim` 与 `node:20-alpine` |
| 磁盘 | 预留 `≥ 10 GB` 可用空间 | 含镜像、公开 CT 数据集及运行时 `STORAGE_ROOT` |

---

## 2. 环境变量清单（`.env`，严禁提交 Git）

对照 `.env.example` 配置：

| 变量名 | 示例值 | 说明 |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+psycopg://medrecon:medrecon@localhost:5432/medrecon` | 宿主机后端连接串（容器内主机名为 `postgres`） |
| `TEST_DATABASE_URL` | `postgresql+psycopg://medrecon:medrecon@localhost:5432/medrecon_test` | 独立集成测试库，绝不污染开发库 |
| `REDIS_URL` | `redis://localhost:6379/0` | Celery Broker 与节流/限流键（容器内 `redis`） |
| `STORAGE_ROOT` | `E:/Projects/Medrecon-studio/data`（容器内 `/data`） | 共享文件存储根目录，数据库仅存相对路径 |
| `JWT_SECRET` | `<至少 32 字节随机串>` | JWT 签名密钥（生产环境必须更换） |
| `DEID_SALT` | `<至少 32 字节随机串>` | DICOM `PatientID` 加盐 HMAC 与日期偏移种子 |
| `INIT_ADMIN_USERNAME` / `INIT_ADMIN_PASSWORD` | `admin` / `<强密码>` | `scripts/seed_users.py` 初始化管理员凭据 |
| `HOST_UID` / `HOST_GID` | `1000` / `1000` | Linux/WSL2 宿主机挂载权限对齐（非 root `appuser`） |
| `EXT_AI_BASE_URL` / `EXT_AI_API_KEY` | 留空（可选） | v2.0 外部 AI/LLM 插件服务配置，未配置时自动走内置规则引擎 |

---

## 3. 日常开发混合模式启动（Windows 宿主机 + Docker 基础设施与双 Worker）

1. **启动基础设施与双 Worker 容器**：
   ```powershell
   docker compose -f deploy/docker-compose.dev.yml up -d --build
   ```
2. **执行数据库迁移与幂等种子初始化**：
   ```powershell
   Set-Location backend
   ..\.venv\Scripts\alembic.exe upgrade head
   Set-Location ..
   .\.venv\Scripts\python.exe scripts/seed_users.py
   .\.venv\Scripts\python.exe scripts/seed_presets.py
   .\.venv\Scripts\python.exe scripts/seed_datasets.py
   ```
3. **启动 FastAPI 热重载（`:8000`）**：
   ```powershell
   Set-Location backend
   ..\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
   ```
4. **启动前端 Vite 开发服（`:5173`）**：
   ```powershell
   Set-Location frontend
   npm run dev
   ```
5. **健康探针核验**：访问 `http://localhost:8000/api/v1/healthz`，应返回 `postgres / redis / storage` 全 `ok`。

> **改了后端接口后刷新前端 TS 类型**：
> `Set-Location frontend; npm run gen:api; npm run typecheck`

---

## 4. 全栈生产级一键部署（`deploy/docker-compose.yml`）

生产编排包含 6 个服务：`nginx`（`:80` 静态站 + `/api/` 反代）、`api`（FastAPI + Uvicorn）、`worker_default`（`q_default`）、`worker_compute`（`q_compute -c 1`）、`postgres`（PG 16）、`redis`（Redis 7）。

### Nginx 关键防踩坑配置（`deploy/nginx/default.conf`）
```nginx
client_max_body_size 512m;      # 防止上传 CTChest / DICOM Zip 触发 413
proxy_request_buffering off;    # 大文件流式透传，不爆 Nginx 临时盘
proxy_read_timeout 300s;        # 兼容大文件流式下载与同步报告生成
```

### 一键启动与横向扩容演示（答辩常用命令）
```powershell
# 1. 全栈构建并后台启动
docker compose -f deploy/docker-compose.yml up -d --build

# 2. 现场演示横向扩容计算节点（并发加速双分支 DAG 与批量跑批）
docker compose -f deploy/docker-compose.yml up -d --scale worker_compute=2

# 3. 现场演示故障隔离（停掉计算节点，验证 API 与调度控制面完全不受影响，运维看板可见队列积压）
docker compose -f deploy/docker-compose.yml stop worker_compute
# 恢复计算节点
docker compose -f deploy/docker-compose.yml start worker_compute
```

---

## 5. 数据维护、临时目录清理与备份建议

1. **目录职责**：
   - `${STORAGE_ROOT}/.tmp` 与 `quarantine/`：上传与解压隔离区，入库 `finally` 自动销毁；若因宿主机断电产生残留超过 24 小时的孤儿目录，可安全清理。
   - `${STORAGE_ROOT}/volumes/`、`runs/`、`reports/`、`attachments/`：受数据库引用，**v1 严禁手工直接删文件**（否则命中历史缓存或查看旧病例时文件缺失）。
2. **日常备份**：
   ```bash
   # 备份 PostgreSQL 数据库
   docker exec medrecon-postgres pg_dump -U medrecon -Fc medrecon > backup_$(date +%Y%m%d).dump
   # 备份共享存储目录
   tar -czf storage_$(date +%Y%m%d).tar.gz ./data/volumes ./data/runs ./data/reports ./data/attachments
   ```

---

## 6. 高频问题与排障清单

| 现象 | 常见原因 | 解决方案 |
| :--- | :--- | :--- |
| 构建镜像报 `auth.docker.io` 超时 | BuildKit 并发拉取基础镜像超时 | 先手动 `docker pull python:3.12-slim` 再 `docker compose up -d --build` |
| 生产环境上传大文件报 `413` | Nginx 默认 `client_max_body_size` 仅 1 MB | 检查 `deploy/nginx/default.conf` 已设 `512m` 并重载 Nginx |
| WSL2 挂载目录报 `PermissionError` | 容器以 `root` 写出目录导致宿主机普通用户无权写 | 确认 `.env` 已配置 `HOST_UID=1000`/`HOST_GID=1000` 且容器运行 `appuser` |
| Worker 改完代码没生效 | Docker Worker 镜像未重建或未开启轮询监控 | 生产/源码变动涉及依赖时执行 `docker compose up -d --build worker_default worker_compute` |
| 并发执行报 PostgreSQL 死锁 | 事务行锁顺序不一致 | 严格遵守全局锁序：**始终先锁 `pipeline_runs`，再锁 `node_executions`** |
| NiiVue 看不到红色掩码或 2D 切片布满白线 | NiiVue 0.46 API 误用 | 确认掩码调用 `nv.volumes[i].setColormapLabel(cmap)` 且设 `setMeshThicknessOn2D(2.0)` 与 `setRadiologicalConvention(true)` |
| 3D Slicer 打开 STL 与 CT 翻转 180° | 缺少 `SPACE=RAS` 80 字节头 | 确认经 `export_stl_ras` 导出，前 80 字节含 `MedRecon binary STL SPACE=RAS` 且不以 `solid` 开头 |
