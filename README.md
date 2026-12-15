# TianJi-Agent

## 安装

在安装了 Git、Bash、sha256sum 和 Python 3.12 的环境，从项目根目录执行：

```bash
bash setup-classics.sh
bash setup-palmistry.sh
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest test_chart test_palmistry
```

首次安装需要联网。典籍脚本按固定提交获取《子平真诠》47 篇，手相脚本按固定提交获取 `tenpai-ai/kanxiang` 手相参考规则及各自上游许可，校验清单通过后再次运行可离线完成。来源与使用范围见 [第三方项目说明](THIRD_PARTY_NOTICES.md)。

## 微信群

群成员首次直接 @天机时会收到玩法示例，每个群按成员分别记一次。私聊在收到添加好友成功通知或首次收到对方消息时发送玩法。两种私聊触发共用同一标记，机器人重启后仍然有效。首条文字问题会继续正常回答。

好友可直接私聊发送文字、起卦或追问，无需 @。私聊只回复到原私聊窗口，对话记录和各群分开。

运行 `bash start.sh` 使用所有群模式。已有群和以后新加入的群都能直接 @天机。要限定群范围，可按下面的命令指定群 ID。

需要查看微信适配层上游源码时，执行 `git submodule update --init vendor/agent-wechat`。在 Linux x86_64 上可从项目根目录安装独立的 `wx`：

```bash
mkdir -p .tools/agent-wechat
( set -eu; cd .tools/agent-wechat
  curl -fL -o wx.download https://github.com/thisnick/agent-wechat/releases/download/v4.7.1/wx-v4.7.1-linux-x64-gnu
  echo '21e793b96c0756fada40a7c8c0edfaffd6086935b466c3885681cc69f609bdb9  wx.download' | sha256sum -c -
  chmod 755 wx.download
  mv wx.download wx
)
```

按[上游说明](vendor/agent-wechat/README.zh-CN.md)登录，需要限定群时用 `.tools/agent-wechat/wx --json chats list` 查群 ID。在已配置 DeepSeek 密钥的终端启动：

```bash
AGENT_WECHAT_ACCOUNT=tianji .venv/bin/python wechat_bot.py '第一个群ID@chatroom' '第二个群ID@chatroom' --wx .tools/agent-wechat/wx
```

将示例 ID 替换为实际群 ID，监听单群时只填一个。程序只处理指定群中直接 @ 当前账号的实时文字消息，按群和发言人分别保留最近互动未满 24 小时的上下文，并回复到提问所在群。群聊记录仅驻留内存，进程重启或发送“结束会话”即可重新开始。群聊无法调用私聊命盘。

### 微信私聊记录

每次新排盘、新起卦各有一条记录。直接追问沿用当前记录，换人排盘请说明“帮我朋友看”或“给我自己看”。首次提供生日而当事人不明确时，机器人会先询问。发送“解读列表”查看编号，“切换解读 2”恢复指定解读；也可描述要找的旧记录，出现多个匹配时按编号选择。

在本人排盘完成后，单独发送“保存为我的命盘”可保存排盘快照。“用我的命盘”可调用快照，“查看我的命盘”显示四柱，“删除我的命盘”清除快照。各次解读仍分别保留。

私聊历史以 SQLite 存放在运行用户的 `$XDG_STATE_HOME/tianji-agent/` 下，未配置时使用 `~/.local/state/tianji-agent/`。账号按 `AGENT_WECHAT_ACCOUNT` 分开，请保持启动账号和状态目录一致。私聊自然语言分流会将当前问题和该联系人的记录索引发送给 DeepSeek，解读时仅使用选中的记录。

私聊按轮写入，解读满 10 轮时后台把最早 4 轮并入摘要，通常留下最近 6 轮。近期历史超过约 16 KB 时提前处理。后台有独立的数据库连接，生成摘要时可继续提问；摘要中断后会重试。30 天前的原话只有在已被摘要覆盖后才会清除。原始命盘、卦盘、引用篇章和出处随解读保留。普通闲聊最多保留最近 6 轮，24 小时无互动后清除。发送“删除解读 2”可删除本人编号 2 的解读和摘要。单独保存的本人命盘通过“删除我的命盘”清除。

首次运行会将旧版私聊历史迁移到逐轮记录。旧数据未记录消息时间，保留期从迁移当天算起。

## 命令行对话

在项目根目录用 Bash 启动 DeepSeek 对话。密钥输入时隐藏。

```bash
read -rsp 'DeepSeek API Key: ' DEEPSEEK_API_KEY
export DEEPSEEK_API_KEY
.venv/bin/python chat.py
```

默认模型为 `deepseek-flash`，可通过 `DEEPSEEK_MODEL` 更改。输入“用神是什么意思？”可体验典籍查询，输入出生资料可排盘，输入 `/quit` 退出。排盘和查书在本地执行，对话及调用结果会发送至 DeepSeek。会话保存在当前进程内。
## 周易问事

在对话中输入 `/起卦 这次合作要留意什么？` 可模拟投三枚铜钱六次。若自行投掷，约定正面记 2、反面记 3，每次三枚相加，第一次为初爻。例如输入 `/起卦 这次合作要留意什么？ | 9 7 7 7 7 7`。6 为老阴、7 为少阳、8 为少阴、9 为老阳。

卦盘在解读请求前显示并保存在本次会话中。直接追问可沿用该卦；显式再次使用 `/起卦` 会建立新卦。引文来自 [ichingpy 的固定版本](https://github.com/JinyangWang27/ichingpy/blob/4eb8c0f7ba49fcd14d062be04a1bec8ba7554139/src/ichingpy/data/iching_zh.json)。

## 手相与面相看图

* **微信群聊与私聊**：
  * **两步触发**：先发送 `@天机 看手相` 或 `@天机 看面相`（私聊也可直接发 `看手相` / `看面相`，可附带关注方向如 `看面相 事业`），再在 10 分钟内发送清晰手掌照或正面照。
  * **一步引用**：先发照片，再引用该照片发送 `@天机 看手相` 或 `@天机 看面相`，即可直接解读。
  * 程序通过 `wx messages media` 拉取图片、在本地完成裁剪与比例测量后发给 `deepseek-flash` 解读，处理完成后立即删除临时原图，历史记录中不保留图片 Base64。
* **命令行测试**：在 `chat.py` 中输入 `/看手相 /path/to/palm.jpg 事业` 或 `/看面相 /path/to/face.jpg 感情`。
* **可选关键点模型**：将 MediaPipe 官方 `hand_landmarker.task` / `face_landmarker.task` 放入 `vendor/mediapipe/` 后，将自动启用 21 点手部与 478 点面部几何比例测量及精准裁剪（无图形界面的 Ubuntu 服务器需安装 `libegl1 libgles2`）。
* 如通过 `DEEPSEEK_MODEL` 切换了纯文本模型，可单独设置 `DEEPSEEK_VISION_MODEL=deepseek-flash` 专供看图使用。

## 免责与隐私说明

* 本项目仅供技术学习与传统文化交流娱乐，所有解读结果不构成医疗、法律、投资或重大人生决策建议。
* 微信消息收发依赖第三方工具 `agent-wechat`，使用者请自行遵守相关平台规范与当地法律法规，勿用于骚扰或违规自动化用途。
* 看手相/看面相照片仅在当轮请求中发送至使用者自行配置的 DeepSeek API，程序本地处理完成后立即删除临时文件，历史记录与 SQLite 数据库中不保存原图数据。

## 许可

本项目原创代码采用 [MIT License](LICENSE)。第三方依赖与上游数据来源见 [第三方项目说明](THIRD_PARTY_NOTICES.md)。
