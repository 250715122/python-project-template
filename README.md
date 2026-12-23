# python-project-template

通用 Python Web 管理后台脚手架。后端是 FastAPI，前端是 Vue 3 管理后台。拿到仓库后改 `.env` 即可接到自己的 PostgreSQL / Redis 等服务，不绑定某一套在运行的环境。

能力规划见 `脚手架能力规划.md`，实施顺序见 `docs/实施计划.md`，编码规范见 `docs/standards/`。

## 能力分层

- 内核始终可用：配置、日志、`request_id`、统一响应、异常、健康检查。什么外部服务都不配时，也可以只跑内核。
- PostgreSQL 是固定业务库，默认启用，地址可配。
- Redis、认证、定时任务、大模型、StarRocks 只读数据源、审计是可选能力，由 `XXX_ENABLED` 控制，默认关闭。启用 Redis 后，只读查询结果会按 `ANALYTICS_CACHE_TTL` 做页面热缓存。
- DolphinScheduler 数据同步尚未实现。
- 部署镜像、Compose 与 CI 属于后续阶段，当前请用本机进程启动。

## 环境要求

- Python 3.12、[uv](https://docs.astral.sh/uv/)
- Node.js 与 npm
- [just](https://github.com/casey/just)
- 可选：独立部署的 PostgreSQL、Redis。本地不需要 Docker。

## 快速开始

```powershell
copy .env.example .env
```

按实际环境填写 `.env`。至少生成 `APP_SECRET_KEY`：

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

安装依赖并启动：

```powershell
just install
just frontend-install
just db-init
just migrate
just dev
just frontend
```

- 后端：<http://127.0.0.1:8000>
- 前端：<http://127.0.0.1:5173>
- 开发环境接口文档：<http://127.0.0.1:8000/docs>

内核模式（不连数据库）把 `DB_ENABLED=false`，然后直接 `just dev`。

启用认证后，用 `ADMIN_INIT_USERNAME` / `ADMIN_INIT_PASSWORD` 创建的管理员首次登录必须改密。用户忘记密码时，由管理员在「用户管理」里重置。

## 常用命令

| 命令 | 说明 |
| --- | --- |
| `just dev` | 启动后端 |
| `just frontend` | 启动前端 |
| `just lint` | 后端 Ruff + mypy |
| `just frontend-lint` | 前端 ESLint + 类型检查 |
| `just test` | 后端测试 |
| `just migrate` | 执行 Alembic 迁移 |
| `just frontend-openapi` | 按后端路由重新生成前端类型 |
| `just scheduler` | 启动定时任务独立进程 |

## 目录

```
backend/     FastAPI 应用、迁移与测试
frontend/    Vue 3 管理后台
scripts/     建库、导出 OpenAPI 等运维脚本
docs/        实施计划与编码规范
deploy/      部署产物（后续阶段补齐）
```

## 配置边界

- `.env`：启动前必须知道的部署配置（连接、能力开关、根密钥）。只提交 `.env.example`。
- 管理后台「系统参数 / 大模型」：运行时可调项，改完即生效。
- 测试必须使用库名包含 `test` 的独立数据库，以及与业务不同的 `REDIS_TEST_DB`。

## 新项目检查清单

1. 复制本仓库，修改项目名与 `APP_NAME`。
2. 填写 `.env`：数据库、Redis、认证、回调地址。
3. 生成足够长的 `APP_SECRET_KEY`，并把 env 文件权限收紧。
4. 若启用 Casdoor，请管理员把回调地址加入白名单。
5. 若启用大模型，申请独立网关令牌，不要把密钥写进代码。
6. 执行 `just db-init` 与 `just migrate`。
