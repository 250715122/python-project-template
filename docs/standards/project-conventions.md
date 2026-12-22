# 项目补充约定

本文件说明本项目在 [Google Python Style Guide](google-python-style-guide.md) 之上的具体落地方式。Google 原文没有覆盖、或与本项目技术栈（FastAPI / SQLAlchemy 2.0 / Pydantic / Loguru / 全异步）有交集的地方，在这里写明。

章节号（如 “3.10.1”）指 Google 原文的章节。

## 1. 直接适用的硬性规则

以下规则 Google 原文已有明确要求，本项目不做改动，这里只列出最容易违反的几条。

| 规则 | 要求 | 原文章节 |
| --- | --- | --- |
| 行宽 | 不超过 80 个字符（长 import、URL 除外） | 3.2 |
| 缩进 | 4 个空格，不使用 Tab | 3.4 |
| 命名 | 模块 / 函数 / 变量 `snake_case`，类 `PascalCase`，常量 `UPPER_SNAKE_CASE`，内部成员前缀 `_` | 3.16 |
| 文件名 | 小写加下划线，后缀 `.py`，不含连字符 | 3.16.3 |
| 注释与文档字符串 | 公开的模块、类、函数必须有 docstring，使用 Google 风格 `Args:` / `Returns:` / `Raises:` | 3.8 |
| 类型注解 | 所有公开函数的参数和返回值都要有类型注解 | 3.19 |
| 异常 | 不使用裸 `except:`；捕获具体异常；不用 `assert` 做业务校验 | 2.4 |
| 默认参数 | 不使用可变对象（`[]`、`{}`）作默认值 | 2.12 |
| 布尔判断 | 用隐式布尔值（`if items:`），与 `None` 比较用 `is` / `is not` | 2.14 |
| 函数长度 | 超过约 40 行时考虑拆分 | 3.18 |
| TODO | 格式 `# TODO: 链接或编号 - 说明` | 3.12 |
| 入口 | 可执行脚本使用 `if __name__ == "__main__":` | 3.17 |
| 抑制 lint | 只能针对具体规则、写符号名，并说明原因：`# pylint: disable=unused-argument  # 框架回调要求此签名` | 2.1 |

## 2. 与本项目技术栈相关的具体约定

### 2.0 例外说明

本节与第 3 节的例外一起，构成对 Google 原文的全部调整。2.2 的 import 规则和 2.7 的 import 排序按第 3 节的例外执行。

### 2.1 日志（Loguru）— 对应 3.10.1

Google 要求日志用“模式字符串 + 参数”，不要用 f-string 预先拼接。Loguru 同样支持延迟格式化，因此：

```python
# 正确
logger.info("用户登录: user_id={}, ip={}", user_id, ip)

# 错误：f-string 会在不输出日志时也做格式化
logger.info(f"用户登录: user_id={user_id}")
```

### 2.2 FastAPI 依赖注入 — 对应 2.12、3.19

不在参数默认值里调用 `Depends(...)`，统一使用 `Annotated`：

```python
# 正确
async def list_users(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> list[UserOut]:
    ...

# 错误：默认值里调用函数，也容易被 lint 报告
async def list_users(session: AsyncSession = Depends(get_session)): ...
```

### 2.3 类型注解 — 对应 3.19

Python 版本固定为 3.12，因此：

- 使用内置泛型：`list[str]`、`dict[str, int]`，不用 `typing.List`、`typing.Dict`；
- 使用 `X | None`，不用 `Optional[X]`；
- 类型检查工具使用 mypy；
- SQLAlchemy 模型字段使用 `Mapped[...]` 注解，Pydantic 模型字段按其自身规则注解。

### 2.4 异步代码

Google 原文没有 async 专章，本项目补充如下：

- 协程函数的 docstring 与普通函数一致；返回异步生成器的函数用 `Yields:`；
- **禁止在 `async def` 里调用阻塞 IO**（`requests`、同步数据库驱动、`time.sleep`），HTTP 调用用 `httpx.AsyncClient`；
- 不使用 `threading` 来绕开异步（原文 2.18 本来也不推荐把线程当作同步手段）。

### 2.5 全局状态 — 对应 2.5

原文不鼓励可变全局状态。数据库引擎、Redis 连接池等资源在 `lifespan` 里创建，挂到 `app.state`，通过依赖注入使用，不写成模块级可变全局变量。

### 2.6 字符串引号 — 对应 3.10

原文要求“同一文件内保持一致”。本项目统一用**双引号**，与 Ruff 格式化默认一致，docstring 使用 `"""`。

### 2.7 import 排序 — 对应 3.13

按原文：每行一个 import（`typing` 等例外除外），分组为标准库、第三方、本项目，各组内按完整模块路径字典序排序，忽略大小写。Ruff 的 isort 规则按此配置（`force-single-line`、`force-sort-within-sections`、`case-sensitive = false`），在搭建工程时写入 `pyproject.toml`。

## 3. 对 Google 原文的例外（已确认）

以下三点 Google 原文的字面要求与主流框架用法或团队习惯有冲突，已于 2026-12-22 确认，作为正式规则执行。

| # | 原文要求 | 本项目规则 |
| --- | --- | --- |
| 1 | 2.2：import 只导入包和模块，不导入单个类 / 函数 | **第三方框架**允许 `from x import Name`（如 `from fastapi import APIRouter`、`from pydantic import BaseModel`）；**本项目自己的代码**仍然只导入模块（如 `from app.core import config`，再用 `config.settings`） |
| 2 | 3.8：注释与文档语言 | **不强制语言**：注释和 docstring 中文、英文均可，同一个文件内尽量保持一致；标识符（变量、函数、类名）一律英文；docstring 格式仍按 Google 风格（`Args:` / `Returns:` / `Raises:`） |
| 3 | 3.2：行宽 80 | 行宽严格 80；超长字符串用括号拼接；提示词放单独的 `.md` 文件加载，不写在代码里 |

## 4. 工具链落地注意事项

本节整理 Google 风格 lint 与中文 docstring 冲突的实测经验，已按本项目工具链（本地 Ruff + mypy，CI 用 pylint + flake8 产出 SonarQube 报告）改写。写代码时就按下面的做法来，不要写完再补。

| # | 现象 | 原因 | 做法 |
| --- | --- | --- | --- |
| 1 | 中文 docstring 的首行被 `D415` 报错 | pydocstyle 不把中文句号 `。` 识别为句子结束符 | 首行仍应以 `。` 或 `.` 结尾（这是写法要求，不放宽）；在 flake8 / Ruff 配置中**忽略 `D415`**，不要为了过检查而改成英文标点 |
| 2 | 参数名 `_frame` 报 C0103（`invalid-name`） | `google-pylintrc` 的 `argument-rgx` 要求以小写字母开头，不允许前导下划线 | 参数名不用 `_` 开头；确实用不到的参数命名为 `unused_` 前缀，如 `def handler(signum, unused_frame)`（符合 `dummy-variables-rgx`） |
| 3 | f-string 里嵌套单引号报 W1405（`inconsistent-quotes`） | `check-quote-consistency=yes`，且本项目统一双引号 | 先把值取到局部变量再拼接：`code = body.get("code")`，然后 `f"code={code}"` |
| 4 | 本地 Ruff 通过，CI 的 flake8 报 E501 | Ruff 格式化默认行宽是 88；pylintrc 里关闭了 `line-too-long` 也不影响 flake8 的 E501 | `pyproject.toml` 里设置 Ruff `line-length = 80`；写的时候就按 80 排版，不要事后补；`.flake8` 同样 `max-line-length = 80` |
| 5 | 测试里的 stub 类的 `__init__` 报 `D107` | 常见配置只豁免 `D100`–`D103`，漏了 `D107` | 对 `tests/` 豁免 `D100`–`D103`、`D107`，不要为此写无意义的 docstring |
| 6 | 本地跑 pylint 报 `InvalidReporterError` | `.pylintrc` 里写死了 `load-plugins=pylint_sonarjson` 和 `output-format=sonarjson`，本地没装插件 | `.pylintrc` 里**不要**写死 `output-format`；CI 中通过命令行传 `--output-format=sonarjson`；本地用 `--output-format=text`；`pylint-sonarjson` 放进 dev 依赖 |

`.flake8` 中测试目录的豁免示例：

```ini
[flake8]
max-line-length = 80
extend-ignore = D415
per-file-ignores =
    tests/*: D100,D101,D102,D103,D107
```

另外两条流程要求：

- 加入新的 lint 规则或升级版本时，先用 `--select` 单独跑一遍看现有代码的基线，再决定是改代码还是在本文件登记例外，不要一次性打开后批量报错。
- `.gitlab-ci.yml` 的 lint 作业必须明确写出“是否阻断合并”（`allow_failure` 取值），不要留默认值。

## 5. 违反规范时怎么办

1. 优先改代码，让它符合规范；
2. 确实无法避免时，用带具体规则名和原因的 `# pylint: disable=...` 局部抑制；
3. 如果某条规则在整个项目里都不合适，在本文件第 3 节新增一条，说明原因，并同步修改 `.pylintrc`。不要在 `.pylintrc` 里悄悄关闭规则。

## 6. 让 AI 遵守规范

本文件和 Google 原文是**给人看的完整版**。Cursor 的 AI 通过 `.cursor/rules/` 下的规则文件获得精简版要点，每次对话自动生效，不需要手动让 AI 去读原文：

| 规则文件 | 生效方式 | 内容 |
| --- | --- | --- |
| `python-style.mdc` | 编辑 `*.py` 时自动加载 | Google 风格要点：命名、docstring、类型注解、import、异常、行宽等 |
| `project-stack.mdc` | 每次对话都加载 | 技术栈、全异步、目录分层、日志、安全等项目级约束，并指向本文件 |

**维护要求**：修改本文件的规则时，必须同步修改对应的 `.mdc` 规则文件，否则 AI 看到的和团队约定会不一致。
