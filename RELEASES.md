# 版本、分支与发布约定

此仓库是多项目工作台（monorepo）。每个项目单独维护版本；历史研究、网站原型和小程序不应被包装为已上线的生产应用。

| 项目 | 初始版本标签 | 分发方式 |
| --- | --- | --- |
| 课件选择下载工具 | `courseware-downloader-v1.1.0` | Release ZIP、GitHub npm registry 上的 `@xchao0919/courseware-downloader@1.1.0` |
| 学术报告与论文排版 Skill | `academic-report-word-v1.0.0` | Release Skill ZIP + 独立方法论 MD |
| QuantLab 历史研究 | `quantlab-v0.7.0` | 研究预发布 ZIP，仅公开源码、脱敏历史统计与测试，不含实盘功能 |
| AXIS K1、打卡小程序、文本工具及学习资料 | 暂无独立版本 | 源码与对应 README；完成独立发布核验后再标记版本 |

初始标签都定位于完成发布基础设施后的同一个经过检查的公开提交，并分别说明项目、版本与限制。后续更新按各项目实际变更递增版本，不回退、移动或覆盖已发布标签。

## 分支

- `main`：稳定且经检查的公开工作台。避免直接提交临时改动。
- `develop`：整合后续独立项目的改进和验证；已验证变更再通过 PR 合入 main。
- 短期开发分支使用 `feat/<project>/<topic>`、`fix/<project>/<topic>` 等，用完按需关闭。无需为每个存放目录创建重复的长期分支。

## 发布

仅在明确推送对应项目版本标签时才触发发布工作流。Release 先验证对应的离线测试或 ZIP 完整性，再构建独立文件；课件 npm 包通过 GitHub Actions 的最小权限 `GITHUB_TOKEN` 发布到 GitHub Packages（不是 npmjs.com）。无需个人令牌。不要发布未经授权的内容、原始行情、行情缓存、账户/服务器配置、真实课程附件或个人资料。其他项目只有明确的源码分发，不自动构建部署。

```sh
# 示例：确认 main、测试、变更范围后，在合适的新版本上创建标注标签。
git tag -a courseware-downloader-v1.1.0 -m "Courseware downloader 1.1.0"
git push origin courseware-downloader-v1.1.0
```

再从 Releases/Actions 核验版本、下载资产和运行结果，失败时先修正根因。不要强推、重写历史或用空标签、空包充数。每个项目许可证以其自身文件为准。
