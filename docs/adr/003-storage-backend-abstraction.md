# ADR-003：采用 `StorageBackend` 抽象层与共享卷存储替代 MinIO 直连

- **状态**：已实施并验收（第 1~3 周全链路稳定运行）
- **日期**：2026-12-20（补录归档：2026-12-21）
- **关联文档**：[docs/architecture.md](../architecture.md) §1、§4.5

## 背景

医学影像系统需要存储大体积 CT 原图、预览图、掩码、二进制 STL、脱敏 DICOM 包、临床截图及报告文件（单文件可达数百 MB）。早期蓝图曾考虑引入 MinIO 并由浏览器通过 Presigned URL 直连下载，但该方案存在三类现实成本与漏洞：
1. 容器内（`minio:9000`）与浏览器侧（`localhost:9000` / Nginx `/storage/`）的 Host 差异会导致 AWS SigV4 签名校验频繁失败并引入额外 CORS 配置；
2. 浏览器直连对象存储会绕过 FastAPI 后端，导致“关键成品下载强制写审计日志”出现审计盲区；
3. 个人 6 周开发周期下多维护一套对象存储集群收益低于排障成本。

## 决策

1. **依赖倒置抽象**：在 `backend/app/core/storage.py` 定义统一的 `StorageBackend` 抽象协议（`put_file`、`open_file`、`exists`、`delete`、`resolve_path`），业务层与 Worker 严禁直接拼接磁盘绝对路径。
2. **首期实现 `LocalVolumeStorage`**：FastAPI 与容器化 Worker 共享同一存储根目录（环境变量 `STORAGE_ROOT`），数据库仅保存规范化的相对路径 `storage_key`（经 `posix.split("/")` 严格拦截 `..`、`.` 与绝对路径穿越）。
3. **统一鉴权流式出口**：所有文件下载均经 `GET /api/v1/artifacts/{id}/file` 与 `/preview` 校验 Bearer JWT、账号启用态、RBAC 及项目白名单权限后，由 `FileResponse` 流式返回；下载 `MESH_STL`、`REPORT_HTML`、`REPORT_DOCX`、`DICOM_ZIP` 时强制写入 `audit_logs`。
4. **演进能力保留**：未来医院生产级多节点或独立 GPU 节点部署时，只需新增 `S3StorageBackend`（MinIO / S3 实现）替换注入即可，业务层与数据库记录零改造。

## 后果

- 彻底消除 SigV4 Host 透传与 CORS 问题，且实现 100% 鉴权与导出审计覆盖。
- 约束：多容器混合开发时必须保证宿主机与容器共享同一宿主机目录（WSL2 下显式配置 `HOST_UID`/`HOST_GID` 防权限冲突），且 `TMPDIR=${STORAGE_ROOT}/.tmp` 避免跨盘拷贝。
