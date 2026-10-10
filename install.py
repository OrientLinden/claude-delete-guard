# -*- coding: utf-8 -*-
"""删除保险安装器（Windows、macOS、Linux 通用）。只依赖 Python 3 标准库。

    python install.py               # 装上（重复跑也没事，会覆盖成最新版）
    python install.py --uninstall   # 卸掉

做的事：
1. 把 guard_delete.py 复制到 ~/.claude/hooks/guard_delete.py。
   已装的那份里 PROTECTED_DIRS（旧版叫 PROTECT）填过工作文件夹的，原样搬到新版里。
2. 把 PreToolUse 钩子并进 ~/.claude/settings.json：别的设置、别的钩子一个不动；
   原文件先备份成 settings.json.bak-时间；JSON 坏了就报错停下，不碰它。
   钩子命令写的是跑本安装器的这个 Python 的完整路径，Claude Code 从哪启动都找得到。
3. 装完拿 rm -rf / 实际调一次钩子，没拦下就报错。

设了 CLAUDE_CONFIG_DIR 的，装到那个目录；也可以用 --config-dir 指定。
"""

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HOOK_NAME = "guard_delete.py"
MATCHER = "Bash|PowerShell"

try:
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
except AttributeError:
    pass


class Fail(Exception):
    pass


def say(msg):
    print("[删除保险] " + msg)


def fwd(path):
    return os.path.abspath(path).replace("\\", "/")


def config_dir(arg):
    d = arg or os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.abspath(os.path.expanduser(d))


def hook_command(python, hook_path):
    return '"%s" "%s"' % (fwd(python), fwd(hook_path))


def is_ours(hook):
    return isinstance(hook, dict) and HOOK_NAME in str(hook.get("command", ""))


def stamp():
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def write_atomic(path, data):
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-", suffix="-" + os.path.basename(path))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def load_settings(path):
    """返回 (settings, 原始字节)；文件不存在返回 ({}, None)。坏了就 Fail，不碰原文件。"""
    if not os.path.exists(path):
        return {}, None
    with open(path, "rb") as f:
        raw = f.read()
    text = raw.decode("utf-8-sig", "strict") if raw else ""
    if not text.strip():
        return {}, raw
    try:
        settings = json.loads(text)
    except ValueError as e:
        raise Fail("%s 不是合法的 JSON（%s）。没改它；请先修好再装。" % (path, e))
    if not isinstance(settings, dict):
        raise Fail("%s 最外层不是 {…}，没改它；请先修好再装。" % path)
    return settings, raw


def pre_tool_use(settings, path, create):
    hooks = settings.get("hooks")
    if hooks is None:
        if not create:
            return None
        hooks = settings["hooks"] = {}
    if not isinstance(hooks, dict):
        raise Fail('%s 里的 "hooks" 不是 {…}，没改它；请先修好再装。' % path)
    groups = hooks.get("PreToolUse")
    if groups is None:
        if not create:
            return None
        groups = hooks["PreToolUse"] = []
    if not isinstance(groups, list):
        raise Fail('%s 里的 "hooks.PreToolUse" 不是 […]，没改它；请先修好再装。' % path)
    return groups


def remove_ours(settings, path):
    """从 settings 里摘掉所有指向 guard_delete.py 的钩子，空掉的组和键一并清掉。返回摘掉几个。"""
    groups = pre_tool_use(settings, path, create=False)
    if groups is None:
        return 0
    removed = 0
    kept = []
    for g in groups:
        if isinstance(g, dict) and isinstance(g.get("hooks"), list):
            inner = [h for h in g["hooks"] if not is_ours(h)]
            n = len(g["hooks"]) - len(inner)
            if n:
                removed += n
                if not inner:
                    continue
                g["hooks"] = inner
        kept.append(g)
    hooks = settings["hooks"]
    if kept:
        hooks["PreToolUse"] = kept
    else:
        del hooks["PreToolUse"]
        if not hooks:
            del settings["hooks"]
    return removed


def save_settings(path, settings, raw):
    if raw is not None:
        backup = "%s.bak-%s" % (path, stamp())
        with open(backup, "wb") as f:
            f.write(raw)
        say("原设置已备份到 " + backup)
    data = (json.dumps(settings, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    write_atomic(path, data)


# 受保护的工作文件夹列表。旧版变量叫 PROTECT，新版叫 PROTECTED_DIRS，两个都认
PROTECT_RX = re.compile(r"^(PROTECTED_DIRS|PROTECT)\s*=\s*(\[.*?\])\s*$", re.M | re.S)


def carry_protect(new_src, old_path):
    """已装的那份里 PROTECTED_DIRS 填了东西，就搬到新版里（名字用新版的）。"""
    if not os.path.exists(old_path):
        return new_src, False
    with open(old_path, "rb") as f:
        old = f.read().decode("utf-8", "replace")
    m = PROTECT_RX.search(old)
    if not m or re.fullmatch(r"\[\s*\]", m.group(2)):
        return new_src, False
    if not PROTECT_RX.search(new_src):
        raise Fail("新版 guard_delete.py 里找不到 PROTECTED_DIRS，没法搬你填过的工作文件夹；没装。")
    return PROTECT_RX.sub(lambda n: n.group(1) + " = " + m.group(2), new_src, count=1), True


def self_check(python, hook_path):
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm -rf /"}}).encode("utf-8")
    try:
        p = subprocess.run([python, hook_path], input=payload, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=30)
        decision = json.loads(p.stdout.decode("utf-8"))["hookSpecificOutput"]["permissionDecision"]
    except Exception as e:  # noqa: BLE001  任何异常都算没装好
        raise Fail("装完自检失败：用 %s 跑钩子没拦下 rm -rf /（%s）。" % (python, e))
    if decision != "deny":
        raise Fail("装完自检失败：钩子对 rm -rf / 给的是 %r，不是 deny。" % decision)


def install(cfg, source, python):
    src = os.path.join(source, HOOK_NAME)
    if not os.path.isfile(src):
        raise Fail("找不到 %s。" % src)
    settings_path = os.path.join(cfg, "settings.json")
    settings, raw = load_settings(settings_path)  # 先读设置，坏了就什么都不动

    hooks_dir = os.path.join(cfg, "hooks")
    hook_path = os.path.join(hooks_dir, HOOK_NAME)
    with open(src, "rb") as f:
        new_src = f.read().decode("utf-8")
    new_src, carried = carry_protect(new_src, hook_path)
    os.makedirs(hooks_dir, exist_ok=True)
    if os.path.exists(hook_path):
        with open(hook_path, "rb") as f:
            if f.read() != new_src.encode("utf-8"):
                shutil.copy2(hook_path, hook_path + ".bak-" + stamp())
    write_atomic(hook_path, new_src.encode("utf-8"))
    say("钩子已放到 " + hook_path + ("（PROTECTED_DIRS 里你填的工作文件夹已原样保留）" if carried else ""))

    self_check(python, hook_path)

    remove_ours(settings, settings_path)
    groups = pre_tool_use(settings, settings_path, create=True)
    groups.append({"matcher": MATCHER, "hooks": [
        {"type": "command", "command": hook_command(python, hook_path), "timeout": 10}]})
    save_settings(settings_path, settings, raw)
    say("已写入 " + settings_path)
    say("钩子命令：" + hook_command(python, hook_path))
    say("装好了。重开 Claude Code 才生效；可以在一个空测试文件夹里让它递归删一次，确认被拦下。")


def uninstall(cfg):
    settings_path = os.path.join(cfg, "settings.json")
    settings, raw = load_settings(settings_path)
    n = remove_ours(settings, settings_path)
    if n:
        save_settings(settings_path, settings, raw)
        say("已从 %s 摘掉 %d 个删除保险钩子" % (settings_path, n))
    else:
        say(settings_path + " 里没有删除保险钩子")
    hook_path = os.path.join(cfg, "hooks", HOOK_NAME)
    if os.path.exists(hook_path):
        os.remove(hook_path)
        say("已删除 " + hook_path)
    say("卸好了。重开 Claude Code 才生效。")


def main(argv=None):
    ap = argparse.ArgumentParser(description="安装或卸载 Claude Code 删除保险")
    ap.add_argument("--uninstall", action="store_true", help="卸载")
    ap.add_argument("--config-dir", help="Claude 配置目录，默认 CLAUDE_CONFIG_DIR 或 ~/.claude")
    ap.add_argument("--source", default=os.path.dirname(os.path.abspath(__file__)),
                    help="guard_delete.py 所在的文件夹，默认和本文件同一个")
    args = ap.parse_args(argv)
    if sys.version_info < (3, 6):
        say("需要 Python 3.6 或更新，现在是 " + sys.version.split()[0])
        return 1
    cfg = config_dir(args.config_dir)
    try:
        if args.uninstall:
            uninstall(cfg)
        else:
            install(cfg, args.source, sys.executable)
    except Fail as e:
        say("失败：" + str(e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
