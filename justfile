set dotenv-load := true
set dotenv-path := ".env"
set windows-shell := ["powershell.exe", "-NoLogo", "-Command"]

backend := "backend"

# 列出所有命令
default:
    @just --list

# 安装后端依赖与 pre-commit 钩子
install:
    cd {{backend}}; uv sync
    cd {{backend}}; uv run pre-commit install --config ../.pre-commit-config.yaml

# 启动开发服务（热重载）
dev:
    cd {{backend}}; uv run uvicorn app.main:create_app --factory --reload --port 8000

# 安装前端依赖
frontend-install:
    cd frontend; npm install

# 启动前端开发服务
frontend:
    cd frontend; npm run dev

# 前端类型检查与 ESLint
frontend-lint:
    cd frontend; npm run lint
    cd frontend; npx vue-tsc -b

# 从 OpenAPI 重新生成前端类型
frontend-openapi:
    cd backend; uv run python ../scripts/dump_openapi.py ../frontend/.openapi.json
    cd frontend; npm run gen:api

# 代码检查：ruff + mypy
lint:
    cd {{backend}}; uv run ruff check .
    cd {{backend}}; uv run ruff format --check .
    cd {{backend}}; uv run mypy app tests

# 自动格式化并修复可自动修复的问题
fmt:
    cd {{backend}}; uv run ruff check --fix .
    cd {{backend}}; uv run ruff format .

# 运行测试（带覆盖率）
test *args:
    cd {{backend}}; uv run pytest --cov {{args}}

# 执行数据库迁移到最新版本
migrate:
    cd {{backend}}; uv run alembic upgrade head

# 按 .env 在目标 PostgreSQL 上创建业务库与测试库（已存在则跳过）
db-init:
    cd {{backend}}; uv run python ../scripts/init_db.py

# 生成迁移：just revision "说明"
revision message:
    cd {{backend}}; uv run alembic revision --autogenerate -m "{{message}}"

# 启动定时任务独立进程
scheduler:
    cd {{backend}}; uv run python scheduler.py

# CI 用：pylint + flake8
lint-ci:
    cd {{backend}}; uv run pylint app --output-format=text
    cd {{backend}}; uv run flake8 app tests

# 依赖安全扫描
audit:
    cd {{backend}}; uv run pip-audit

# 构建镜像（阶段 10 完善）
build:
    @echo "阶段 10 实现"
