# 项目与研究工作台 · Project & Research Lab

量化研究、实用脚本、Web 原型和开发学习资料的独立项目集合。每个项目有自己的依赖、使用方式及数据要求；本仓库不是一个需要统一安装的应用。

## 项目导航

| 项目 | 类型 / 当前状态 | 快速入口 |
| --- | --- | --- |
| 📈 **QuantLab** | A 股量化 · 历史研究、独立行情质量诊断 | [项目说明](QuantLab/README.md) · [历史结果](QuantLab/docs/historical_summary.html) · [AData](QuantLab/adata_shadow/README.md) |
| 📚 **课件选择下载工具** | 浏览器脚本 · 手动选取授权附件 | [安装与使用](courseware-downloader/README.md) · [离线测试](courseware-downloader/test_selection.cjs) |
| 🧰 **文本处理工具** | Python 命令行 · 文本提取与章节整理 | [使用说明](cc内容/文本处理工具/README.md) |
| 🌐 **AXIS K1** | 工业设备静态网页 · 设计原型 | [设计说明](cc内容/axis-k1-landing/README.md) · [定稿页面](cc内容/axis-k1-landing/prod.html) |
| 📱 **打卡小程序** | 微信小程序 + 云开发 · 项目源码 | [配置与部署](cc内容/打卡小程序/README.md) |
| 📖 **开发学习文档** | Claude、Codex、Skills 学习笔记 | [文档目录](cc内容/docs/) · [Skills 指南](cc内容/06-17-skills使用指南.md) |
| 📄 **学术报告与论文排版 Skill** | Agent Skill · Word 模板、参考文献与交叉引用 | [Skill 说明](skills/README.md) · [下载包](skills/academic-report-word-skill.zip) |
| ⚙️ **配置与附件** | 工具配置及 Excalidraw 设计资料 | [配置](config/) · [附件](附件/) |

## 版本分支与下载

- **main**：经过核验的正式公开源码；**develop**：后续开发与测试的集成分支。
- **[Releases](https://github.com/xchao0919/git/releases)** / **[Tags](https://github.com/xchao0919/git/tags)**：按独立项目追踪版本，而不是把多项目误当一个应用。
- **[Packages](https://github.com/xchao0919/git/packages)**：课件脚本以 npm 文件包分发；Skill 及量化研究分别通过 ZIP 和源码快照分发。
- [版本规则、发布流程和项目边界](RELEASES.md)

## 最新项目进展

截至 2027-01-02：

- **QuantLab**：公开源码包含 V4 年度训练、V5 执行与风险研究（含 Rust 回放一致性验证）、V6 连续历史回放和 V7 风险/稳健性检验。独立前瞻模拟环境已完成初步准备，实际 2027 年交易日表现尚待验证；私有运行环境、实时账本、权重及云端运维配置不在公开仓库。
- **AData 行情质量诊断**：新增独立数据源检查模块与14项离线测试。休市样本发现成交量单位异常和历史日线返回异常；开市后需要再验证。未接入模拟交易策略或账户。
- **学术报告与论文排版 Skill**：已发布可移植 Word 排版流程、模板规范、交叉引用与参考文献检查脚本。
- **课件选择下载工具**：超星学习通与 Tronclass 均支持油猴版和控制台版；默认扫描而不下载，逐项或批量选择后才发起下载，提供离线回归测试。
- **AXIS K1**：双版本对比页与 FORGE 深色定稿页分离；产品名称、规格、案例和联系信息均为设计占位。
- **打卡小程序 / 文本处理工具**：保留独立项目和使用说明。实际云环境按使用者自行配置；文本处理在本地执行。

## 仓库结构

```text
.
├── QuantLab/                    # A 股量化研究
│   ├── history_2008/            # 历史数据研究和验证
│   ├── optimization_next/      # 资讯增强与策略优化
│   ├── research_v5/             # 执行、波动率及 Rust 验证
│   ├── research_v6/             # 连续年度回放
│   ├── research_v7/             # 风险约束与稳健性对照
│   ├── adata_shadow/            # 独立行情质量诊断与回归测试
│   ├── talyx_reference/         # 可选外部终端适配器
│   └── docs/                    # 脱敏汇总、清单与历史报告
├── courseware-downloader/       # 课件选择下载工具
├── skills/                     # 可移植 Agent Skills
├── cc内容/
│   ├── axis-k1-landing/         # 静态网页设计
│   ├── 打卡小程序/              # 小程序与云函数
│   ├── 文本处理工具/            # 本地转换脚本
│   └── docs/                    # 开发学习文档
├── config/                     # 工具配置
└── 附件/                       # 图形与设计资料
```

## 从这里开始

- **只想查看量化研究结果**：打开 [历史汇总 HTML](QuantLab/docs/historical_summary.html) 或 [V7 对照 JSON](QuantLab/research_v7/robustness/v7_comparison.json)。GitHub 源码页展示 HTML 文件内容；如需完整图表，可下载 HTML 后在本地浏览器打开。
- **复现量化实验**：先阅读 [QuantLab README](QuantLab/README.md)，准备合规历史数据，使用各自独立的 Python 环境。公开快照不是开箱即用的交易服务。
- **课件工具**：进入 [课件下载脚本](courseware-downloader/README.md)，选择平台和运行方式；只下载自己有权限保存的资料。
- **文本工具**：阅读 [命令行用法](cc内容/文本处理工具/README.md)，用已有 Python 运行，无需云服务器。
- **网页与小程序**：网站可本地预览；小程序需要微信开发者工具和自己的云开发环境。

## 维护与安全

1. 独立项目在各自目录维护；变更先核对依赖、文档入口和测试，保留历史实验记录。
2. 仅提交可分享的代码、文档和脱敏统计。原始数据、模型权重、实时账户状态、交易明细、缓存和日志在私有目录或授权备份中维护。
3. 不提交任何密钥、访问令牌、账号信息、服务器真实地址、私有配置或未获授权的第三方资料。示例配置使用占位符。提交前检查暂存区。
4. 历史量化研究不代表未来收益；必须评估样本外表现、成交限制、费用、数据质量和风险，禁止将历史诊断直接等同实盘能力。
5. 各项目分别遵守其适用许可证；仓库根目录不授予统一许可证，也不转授第三方资料版权。

[返回项目导航](#项目导航)
