# TianJi-Agent

## 安装

在安装了 Git、Bash、sha256sum 和 Python 3.12 的环境，从项目根目录执行：

```bash
bash setup-classics.sh
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest test_chart
```

首次安装需要联网。典籍脚本按固定提交获取 47 篇及上游许可，校验清单通过后再次运行可离线完成。来源与使用范围见 [第三方项目说明](THIRD_PARTY_NOTICES.md)。

## 微信群

群成员首次直接 @天机时会收到玩法示例，每个群按成员分别记一次。私聊在收到添加好友成功通知或首次收到对方消息时发送玩法。两种私聊触发共用同一标记，机器人重启后仍然有效。首条文字问题会继续正常回答。

好友可直接私聊发送文字、起卦或追问，无需 @。私聊只回复到原私聊窗口，对话记录和各群分开。

运行 `bash start.sh` 使用所有群模式。已有群和以后新加入的群都能直接 @天机。要限定群范围，可按下面的命令指定群 ID。

需要查看微信适配层上游源码时，执行 `git submodule update --init vendor/agent-wechat`。在 Linux x86_64 上可从项目根目录安装独立的 `wx`：

```bash
mkdir -p .tools/agent-wechat
( set -eu; cd .tools/agent-wechat
  curl -fL -o wx.download https://github.com/thisnick/agent-wechat/releases/download/v3.0.0-beta.5/wx-v3.0.0-beta.5-linux-x64-gnu
  echo '810461f5d30162e6c28de72d9c91f1e81f14e8742c4b702c76e785dc2cf81d57  wx.download' | sha256sum -c -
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
