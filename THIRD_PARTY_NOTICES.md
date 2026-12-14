# 第三方项目与数据来源

| 用途 | 上游与固定版本 | 获取方式和许可 |
|---|---|---|
| 公农历、四柱和大运 | [6tail/lunar-python v1.4.9](https://github.com/6tail/lunar-python/tree/v1.4.9) | 从 PyPI 安装。项目代码为 MIT，版权归 6tail。 |
| 三钱起卦、卦辞与爻辞 | [JinyangWang27/ichingpy 固定提交](https://github.com/JinyangWang27/ichingpy/tree/4eb8c0f7ba49fcd14d062be04a1bec8ba7554139) | pip 从上游安装。项目代码为 MIT，版权归 Jinyang Wang。天机显示该版本的中文转录；主仓库通过依赖声明引用上游包，英文译文的单独再分发权未经本项目核实。 |
| 《子平真诠》47 章 | [Zefyr1120/pi-classics-kb 固定提交](https://github.com/Zefyr1120/pi-classics-kb/tree/7b0f5bb354c903a6de65b27fd8156de120a7ab2b/古籍/子平/子平真诠) | 安装脚本从上游获取完整篇章，连同上游 LICENSE 本地保存。上游对代码与脚本采用 MIT，说明古籍原文属公有领域，整理与校勘成果使用或再分发时需注明来源。天机保留分节并提供具体引文的版本和行号。 |
| 手相与面相参考规则 | [tenpai-ai/kanxiang 固定提交](https://github.com/tenpai-ai/kanxiang/tree/2a4973d4ca76db2e8669e710cdf779ac383b2b5c/skills/tenpai-kanxiang/references) | 安装脚本从上游获取 `shouxiang.md` 与 `mianxiang.md`，连同上游 LICENSE 本地保存。项目代码与文档为 MIT，版权归 timerzz。天机按二级标题分节查询并提供具体引文的版本和行号。 |
| 微信消息收发 | [thisnick/agent-wechat 固定提交](https://github.com/thisnick/agent-wechat/tree/9b47c28ecd88826b013e33c4ffbf6f7eb51b8de8) | 源码以 Git 子模块引用；CLI 独立从 v3.2.1 发布页下载。上游原创代码为 MIT，版权归 Nick Yu 及贡献者。随附组件各自适用上游列出的许可。[CLI 第三方声明](https://github.com/thisnick/agent-wechat/blob/9b47c28ecd88826b013e33c4ffbf6f7eb51b8de8/packages/cli/THIRD_PARTY_NOTICES.txt) |
| 图像预处理与掌纹增强 | [opencv/opencv-python](https://github.com/opencv/opencv-python)（`opencv-python-headless`） | 从 PyPI 安装。OpenCV 与包装脚本采用 Apache-2.0 / MIT 许可。 |
| 手部与面部关键点检测 | [google-ai-edge/mediapipe](https://github.com/google-ai-edge/mediapipe)（`mediapipe` 及可选 `.task` 模型） | 从 PyPI 安装，可选 `.task` 模型从官方发布地址下载，采用 Apache-2.0 许可。 |

运行时安装的 Python 包保留各自发行包中的许可文件。DeepSeek 通过远程 API 调用，密钥由运行环境提供。
