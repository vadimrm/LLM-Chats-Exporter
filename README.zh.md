# Z.ai Chats Exporter by Vadim R.M. ver. 2.38

将本地的 **ZCode © Z.ai** 和 **AutoClaw © Z.ai** 聊天记录导出为 **Markdown、TXT、JSON 和 HTML** 格式的文件 — 包括归档和已删除的对话。

这是适用于 Windows 8.1 及更高版本的桌面程序，它读取本地的 ZCode 和 AutoClaw 聊天数据库，把所选对话保存为文件 — 用于阅读、搜索、打印和转发。
程序只使用数据库的**本地副本**，无需关闭 ZCode 和 AutoClaw；更新本程序的本地副本时，它们的源数据库以只读方式打开。

这是非官方工具，与 Z.ai 无关，不向网络发送任何数据，
不进行任何恶意操作，程序的完整源文本开放供您审查。

[English](README.md) · [Русский](README.ru.md) · **中文**

Copyright © 2026 by Vadim R. Madgazin, All Rights Reserved.

![Z.ai Chats Exporter ver. 2.38 — 程序主窗口](screenshots/ZAICHEXP-ver-2.38.png)

## 快速开始

1. 从 [release](release/) 文件夹（或 [Releases](https://github.com/vadimrm/LLM-Chats-Exporter/releases)）把 `ExportChat.exe`、`db_profiles.cfg`、`lang_russian.1`、`lang_english.2`、`lang_chinese.3` 下载到同一个文件夹。
2. 运行 `ExportChat.exe`。如果您的电脑上装有 AutoClaw 或 ZCode，程序会自己找到它们的数据库。
   如果没有 — 点击「SQL数据库路径」按钮，指定文件所在位置：`runtime.sqlite`（AutoClaw）或 `db.sqlite`（ZCode）。
3. 对问题「没有 … 数据的本地副本，要导入吗？」
   回答「是」：程序会建立自己的数据库本地工作副本，源数据库不会被修改。
4. 点击对话窗口中的行勾选所需对话，然后勾选格式（MD、TXT、JSON、HTML），点击「导出所选对话」按钮。生成的文件在导出文件夹里（默认是程序所在的文件夹），可用「打开导出文件夹」按钮打开。

关于窗口和文件的更多说明见 [MANUAL.zh.md](MANUAL.zh.md)；相对 2.00 版的更改见 [CHANGES.zh.md](CHANGES.zh.md)。

## 功能

- 两种模式 — **Zcode Chats**（数据库 `db.sqlite`）和 **AutoClaw Chats**（数据库 `runtime.sqlite`）；程序记住上次的模式；每种模式有自己的对话列表和自己的数据库路径；
- 对话列表：☑ 勾选（点击行，按住 Shift 键选择范围，「全选」/「取消选择」按钮），任意列排序，「搜索对话：」字段，列宽可用鼠标调整并记住；列为「项目」「对话」「类型」「数」「令牌」（以 Token 计的上下文大小）「更新时间」「创建时间」；
- **隐藏和已删除的对话**：勾选「显示隐藏对话」可看到标记为 `del`（已删除）、`arch`（归档）、`wfchld`、`selchat` 的对话 — 见下文「已删除的对话」；
- 四种格式 — **MD、TXT、JSON 和 HTML**，每种格式在「导出选项」矩阵中有自己的一组复选框；所有所选对话和所选格式一次导出完成；复选框「导出为一个文件」可让整个导出生成为一个文件（html 格式会为各对话的单独 html 文件生成一个总的目录文件）；
- **HTML** — 可直接在浏览器中打开的页面：无需程序即可在任何设备上打开，开头是「目录」（点击即跳到相应位置），人的提示词用背景色突出，打印为 PDF — 直接在浏览器中进行；
- **「复制对话文件」** — 用户附件和模型创建的文件复制到导出文件旁的「<对话名>.files」文件夹：图片可从 HTML 中打开，文本文件 — 在单独的查看页面上打开；
- 每个导出文件都有详细的头部：项目、类型、会话、日期、「消息：N / M（请求/回答）」、文件、模型 — 每个模型带它的上下文窗口和输出上限、带真实模型窗口占比的上下文 Token 数（这些数字只在导出器能访问 SQL 数据库之外的 ZCode 附加文件 — 套餐与模型目录 — 时才正确，否则不打印）、自动压缩、累计消耗 Token；
- 工具调用和中间回复 — 通过复选框控制，共用「结果最大长度（字符）」数字字段中的限制（0 — 不限制）；「预设：模型的当前上下文」预设 — 导出自动压缩后模型实际看到的内容（压缩历史摘要 + 存活剩余部分）；
- ZCode 已取消的回合和被应用折叠为粘贴文本文件的长提示词，在导出中显示并带有说明；
- 「中止导出」 — 随时停止系列导出，即使导出已陷入循环；状态栏显示已完成的文件数；
- 安全的数据库导入：通过 SQLite backup API 刷新本地副本（AutoClaw/ZCode 运行时也可用）；替换前先校验，并保留**前三个版本**（exe 旁的 ZCodeData / AutoClawData）；
- 程序中的所有文本均可复制：自带对话框的文本可选择，在界面任何位置右键复制（输入框、表格行与表头、状态栏、窗口标题）；
- 界面与导出语言：俄语、英语、中文 — 以及任何其他（自己的）语言：全部字符串在 exe 旁可编辑的语言文件 `lang_russian.1`、`lang_english.2`、`lang_chinese.3` 中；
- 完全便携：无需安装，不写注册表和 %APPDATA%。

## 已删除的对话与恢复

导出器甚至能显示**已删除**的对话：只要本地数据库副本尚未刷新，对话在其中仍然存在。

> **误删了对话？** 不要关闭 ZCode（AutoClaw）。启动导出器并按名称搜索 — 它很可能还完整地留在你的本地数据库副本里。如果没有，请用「更新SQL数据库」按钮刷新本地数据库，勾选「显示隐藏对话」，寻找标记为 `del` 的对话。
> 
> **一般建议：** 在每个工作日结束时刷新本地 SQL 数据库。导出器在 `ExportChat.exe` 旁的 `ZCodeData`（`AutoClawData`）文件夹中保留数据库的前三个版本（`.bak1`–`.bak3`），因此前一天误删的对话可以从旧的副本中找回。

## 系统要求

- Windows 8.1 或更高版本，64 位（已在 8.1、10 和 11 上测试）；Windows 7 上不能运行。
- 本机无需 Python、AutoClaw 和 ZCode：本地数据库是普通文件，可以复制到另一台电脑上，再通过「SQL数据库路径」按钮指定。

## 安装与运行

程序是便携的：它需要的一切都在 `ExportChat.exe` 旁 — `db_profiles.cfg`（标准数据库路径）和 [release](release/) 文件夹中的语言文件 `lang_russian.1`、`lang_english.2`、`lang_chinese.3`。设置（`ExportChat.cfg`）、本地数据库副本（`ZCodeData`、`AutoClawData`）和导出文件夹在首次启动时出现在旁边 — 程序文件夹可以整个搬到另一台电脑上。

从源码构建程序（Python 3.10+）：`python frontend\main.py`。重新打包 exe — `src\build\build.bat`（PyInstaller）。

## 格式

| 格式 | 内容 |
| --- | --- |
| `md` | 原样保留标记：标题、列表、表格、代码 |
| `txt` | 纯文本：标题、列表和强调按聊天窗口的样子排版，代码 — 成块；输出行不超过 120 个字符 — 超出时添加换行 |
| `json` | 结构化：`session`（头部）+ `turns[]`（请求、回答、附件、工具） |
| `html` | 带有「目录」的浏览器页面：与 `md` 相同的内容，带样式；不含 JS 脚本 |

文件名：`AC-YYYY-MM-DD 名称.ext` / `ZC-YYYY-MM-DD 名称.ext`；重复导出不覆盖已有文件（添加后缀 ` (1)`、` (2)`…）。`.md`/`.txt` 的 BOM 标记 — 通过「UTF-8 Byte Order Mark」复选框（默认开启）；JSON 和 HTML 永不带 BOM。

![Z.ai Chats Exporter ver. 2.38 — 浏览器中的 HTML 导出对话](screenshots/ZAICHEXP-ver-2.38-html.png)

## 工作原理

程序读取数据库的**本地副本**：AutoClaw — `%APPDATA%\AutoClaw*\accounts\<id>\runtime\runtime.sqlite`，ZCode — `~/.zcode/cli/db/db.sqlite`（含 `tasks-index.sqlite`）。副本通过 SQLite backup API 创建和刷新 — 即使 AutoClaw/ZCode 正在运行也保持一致；源数据库从不被程序修改。为了导出头部的上下文行和模型上限，程序还读取 ZCode 自己的套餐与模型目录（由 ZCode 本身创建在 `~/.zcode/` 文件夹中）以及个人的套餐设置。「SQL 数据库：」字段为空时，程序只检查 `db_profiles.cfg` 中的标准位置 — 不读注册表，也不在磁盘上搜索。数据库路径在 exe 旁人工可编辑的 `db_profiles.cfg` 中配置 — 存储位置变化时直接改文本即可，无需重新打包 exe。

## 仓库结构

- `release/` — 成品包：`ExportChat.exe`、`db_profiles.cfg`、`lang_russian.1`、`lang_english.2`、`lang_chinese.3`、简要说明；
- `src/` — 源码（backend — 导出引擎，frontend — 界面与测试，build — 打包）；
- `screenshots/` — 截图；
- `docs/dev/` — 历史项目文档。

## 限制

- 数据库结构为内部格式且无文档：AutoClaw/ZCode 更新可能改变它（届时程序会如实报错，不会损坏数据）。数据库的路径和格式已在 AutoClaw 2.3.1.406 — 2.8.3 和 ZCode 3.17.2.9661 — 4.2.1 上验证。
- 附件：不勾选「复制对话文件」 — 只有名称、类型和大小；勾选后 — 复制每个不超过 10 MB 的文件。
- 开启工具调用时文件增长很快。

## 如果出了问题

在 GitHub 上提交错误报告：

1. 打开 <https://github.com/vadimrm/LLM-Chats-Exporter/issues> 并点击 **New issue**；
2. 描述问题以及触发问题的操作步骤；
3. 附上状态栏或错误窗口的文本（右键或 Ctrl+C 均可复制），并注明程序版本（显示在窗口标题中）。

## 许可证

见 [LICENSE](LICENSE) 文件。
