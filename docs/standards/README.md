# 编码规范

本项目的 Python 代码遵循 **Google Python Style Guide**。所有后端代码（包括 AI 辅助生成的代码）都必须按本规范编写和评审。

## 文件说明

| 文件 | 说明 |
| --- | --- |
| [`google-python-style-guide.md`](google-python-style-guide.md) | Google Python 风格指南原文（英文，未修改） |
| [`google-pylintrc`](google-pylintrc) | Google 官方 pylintrc 原文（未修改） |
| [`project-conventions.md`](project-conventions.md) | 本项目在 Google 规范之上的补充约定与例外（中文） |

## 来源

- 原文：<https://google.github.io/styleguide/pyguide.html>
- 仓库：<https://github.com/google/styleguide>（`gh-pages` 分支的 `pyguide.md` 与 `pylintrc`）
- 下载日期：2026-12-22
- 许可：Google 风格指南以 [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/) 发布，`pylintrc` 为 Apache 2.0（文件头有版权声明）。保留原文不改动，仅作内部参考与检查使用。

## 如何更新

原文文件不要手工修改。需要更新时重新下载覆盖，并更新上面的“下载日期”：

```powershell
curl.exe -L -o docs/standards/google-python-style-guide.md https://raw.githubusercontent.com/google/styleguide/gh-pages/pyguide.md
curl.exe -L -o docs/standards/google-pylintrc https://raw.githubusercontent.com/google/styleguide/gh-pages/pylintrc
```

公司网络下如需代理，加 `-x http://127.0.0.1:7890`。

## 优先级

1. 本项目的补充约定（`project-conventions.md`）
2. Google Python Style Guide 原文
3. PEP 8

补充约定与 Google 原文冲突时，以补充约定为准，且必须在 `project-conventions.md` 中写明原因。

## 自动检查

- 项目根目录的 `.pylintrc` 基于 `google-pylintrc`，`.flake8` 对齐 Google 风格（行宽 80、Google docstring）。
- CI 流水线（GitLab CI）运行 pylint 和 flake8，并把结果交给 SonarQube。
- 本地开发建议用 Ruff 做快速检查和格式化，配置与上述规则保持一致。

## AI 辅助开发

Cursor 通过 `.cursor/rules/` 获得本规范的精简版，每次对话自动生效，无需手动让 AI 读原文。规则文件与本目录的对应关系和维护要求见 [`project-conventions.md`](project-conventions.md) 第 6 节。
