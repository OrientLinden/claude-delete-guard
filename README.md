# 删除保险（claude-delete-guard）

Claude Code 的 PreToolUse 钩子：拦下递归删除、删盘根、删用户目录、格式化清盘这类命令。
判法见 [guard_delete.py](guard_delete.py) 开头的说明。只依赖 Python 3.6+ 标准库。

## 一行安装

**Windows**（在 PowerShell 里粘贴）：

```powershell
irm https://raw.githubusercontent.com/OrientLinden/claude-delete-guard/main/install.ps1 | iex
```

**macOS / Linux**（在终端里粘贴）：

```sh
curl -fsSL https://raw.githubusercontent.com/OrientLinden/claude-delete-guard/main/install.sh | sh
```

装完**重开 Claude Code** 才生效。建议在一个空的测试文件夹里让它递归删一次，确认被拦下再放心用。

重复运行就是升级到最新版；`guard_delete.py` 里 `PROTECTED_DIRS` 填过的工作文件夹会原样保留（旧版里叫 `PROTECT` 的也认）。

## 卸载

**Windows**：

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/OrientLinden/claude-delete-guard/main/install.ps1))) -Uninstall
```

**macOS / Linux**：

```sh
curl -fsSL https://raw.githubusercontent.com/OrientLinden/claude-delete-guard/main/install.sh | sh -s -- --uninstall
```

## 安装器做了什么

1. **找一个能用的 Python 3.6+。**
   - Windows 依次试 `py -3`、`python`、`python3`，每个都真跑一下。微软商店那个假的 `python`（一运行就叫你去商店装）跑不通，会被跳过。
   - macOS 上没装命令行工具时，`/usr/bin/python3` 只是个会弹安装框的空壳，会被跳过。
   - 一个都找不到就报错停下，告诉你怎么装 Python，什么都不改。
2. **把 `guard_delete.py` 放到 `~/.claude/hooks/`**（Windows 是 `C:\Users\你\.claude\hooks\`）。设了 `CLAUDE_CONFIG_DIR` 的放到那个目录下。
3. **拿 `rm -rf /` 真调一次钩子**，没拦下就报错，不写设置。
4. **把钩子并进 `~/.claude/settings.json`。**
   - 别的设置、别的钩子一个不动；重复安装不会重复添加。
   - 改之前先备份成 `settings.json.bak-时间`。
   - 原文件不是合法 JSON 就报错停下，一个字不改。
   - 钩子命令写的是 Python 的完整路径，Claude Code 不管从哪启动都找得到它。

## 不用一行命令、手动装

把仓库下载下来，在仓库文件夹里运行：

```sh
python install.py              # Windows
python3 install.py             # macOS / Linux
python3 install.py --uninstall # 卸载
```

用哪个 Python 运行，钩子就用哪个 Python。

## 自检

```sh
python guard_delete_test.py   # 判法用例
python install_test.py        # 安装器用例（在临时文件夹里装卸，不碰你真正的 ~/.claude）
```

## 要知道的

钩子只看命令文字：先写进脚本文件再运行的删除，它看不到。备份和版本记录照样要有。
