# Einfacht-Paper-Kit

[![CI](https://github.com/ArchivalEra/Einfacht-Paper-Kit/actions/workflows/ci.yml/badge.svg)](https://github.com/ArchivalEra/Einfacht-Paper-Kit/actions/workflows/ci.yml)
[![License: AGPL-3.0-or-later](https://img.shields.io/badge/License-AGPL--3.0--or--later-blue.svg)](LICENSE)
[![Powered by Einfacht](https://img.shields.io/badge/Powered%20by-Einfacht%20(MPL--2.0)-2ea44f.svg)](https://github.com/ArchivalEra/Einfacht)
[![declauded](https://raw.githubusercontent.com/delip/declauded/main/declauded.svg)](https://github.com/delip/declauded)

[English](README.md) | 中文

仅含框架的可复现学术论文流水线与校验门禁。**不包含任何真实论文、数据集、机构素材或第三方受版权保护原件。**

## 核心链路

全文每个报告数值都经过同一条确定性血缘链。单靠排版检查无法拦住手写死的过期数字；本链路在源文件、抽取、拼装与归档每一段拦停漂移。

```mermaid
flowchart TD
  A["源文件 + CSV"] --> B["compute.py — 派生日志"]
  B --> C["export_metrics.py — require_match -> metrics.json"]
  C --> D["tools/assembly.py — [[key|filter]] + assemble_table"]
  D --> E["tables_assembled.json + DOCX + LibreOffice PDF"]
  E --> F["reflect-local/check_*.py"]
  F --> G["SHA256SUMS + tar.gz（干净解压校验）"]
```

## 运行合成示例

需要 Python 3.11+、`python-docx`、`pymupdf`、`pillow`、LibreOffice（`soffice`），以及本地检出的 [Einfacht](https://github.com/ArchivalEra/Einfacht)（`zreflect/`）。

```bash
# 全链路实跑：源文件 -> 指标抽取 -> 拼装 -> DOCX/PDF -> 现场门禁 -> 校验归档
python3 examples/minimal_paper/scripts/run_pipeline.py --zreflect /path/to/Einfacht/zreflect

# 爆破测试：依次篡改源文件、DOCX XML 与 metrics.json，均须非零退出
python3 examples/minimal_paper/demo_rot.py --zreflect /path/to/Einfacht/zreflect
```

`demo_rot.py` 验证的三类腐烂场景：
- 改动 `raw/source_notice.html` 中一个数字 → `check_raw_sources.py` 非零退出（SHA-256 / 摘录不符）。
- 绕过模板在成稿 DOCX XML 中硬改过期数值 → `check_provenance_fixture.py` 非零退出（缺失期望值）。
- 删除 `data/metrics.json` 中一个键 → `tools.assembly.render_fact_template` 抛出 `KeyError`。

## 目录索引

| 路径 | 职责 |
|---|---|
| `tools/` | `assembly.py`、`workspace.py`、`new_paper.py`、`check-license-l2.py`（来自 [Static-Contract](https://github.com/ArchivalEra/Static-Contract) 的离线 SPDX/OSADL/ORT L1–L8 校验器）及 `openxml_tool/`。 |
| `reflect-local/` | 通用 `check_*.py` 门禁（溯源、原件哈希、题注连续性、PDF 版式、正文排版、防泄漏、目录架构、文档路径）、`hook.py` 及 JSON 配置模板。 |
| `examples/minimal_paper/` | 完全合成的传感器校准演示（`run_pipeline.py`、`demo_rot.py`、配置 schema）。 |
| `.github/workflows/ci.yml` | 覆盖 `ubuntu-latest`、`windows-latest`、`macos-latest` 的自动化 CI 矩阵。 |
| `AGENTS.md`、`skills/` | 仓库边界红线与手动调用的踩坑速查卡（`/einfacht-paper-kit`）。 |

## 对接 Einfacht

在自己的论文工作区中安装上游 [Einfacht](https://github.com/ArchivalEra/Einfacht)（`zreflect/`）并与本仓文件配合使用；如需带外审批回执，可搭配 [Einfacht-Approver](https://github.com/PlumHelper/Einfacht-Approver)。请勿将 `zreflect/` 硬拷贝进本仓，配置与升级请直接参照上游文档。

## 许可

- **框架代码**（`reflect-local/`、`tools/`、`.github/`、`examples/*/scripts/`、`examples/*/demo_rot.py`）：**[GNU AGPL-3.0-or-later](LICENSE)**（未经修改的 OSI 协议原文）。作为网络服务运行时，须按 §13 履行修改源码披露义务。
- **文档与配置示例**（`*.md`、`*.json`、合成示例数据）：**CC-BY-4.0**（[`LICENSES/CC-BY-4.0.txt`](LICENSES/CC-BY-4.0.txt)）。
- **许可契约（L1–L8，fail-closed）**：[licenses.json](licenses.json)，由 `python3 tools/check-license-l2.py --base .` 离线核验。

## 立场

[`declauded`](https://github.com/delip/declauded) 徽标仅表达作者个人立场；约束框架代码的法律许可以 [LICENSE](LICENSE) 中的原版 GNU AGPL-3.0-or-later 文本为准。
