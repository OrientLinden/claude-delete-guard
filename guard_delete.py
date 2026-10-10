# -*- coding: utf-8 -*-
"""Claude Code 删除保险（通用版，2026-10-08）。PreToolUse 钩子，拦递归删除。
起因：10-06 有人在 Windows 上，PowerShell 5.1 引号转义出错，一条删子文件夹的命令变成了删整个 C 盘。

装法：
1. 把本文件放到 用户目录/.claude/hooks/guard_delete.py
2. 在 用户目录/.claude/settings.json 里加（已有 "hooks" 就并进去）：
   {"hooks": {"PreToolUse": [{"matcher": "Bash|PowerShell", "hooks": [
       {"type": "command", "command": "python \"C:/Users/你的用户名/.claude/hooks/guard_delete.py\"", "timeout": 10}]}]}}
   路径写完整的、用正斜杠；python 要能在终端里直接运行（不行就换成 python.exe 的完整路径）。
3. 下面 PROTECTED_DIRS 里填上你自己的工作文件夹（不填也能用）。
4. 重开 Claude Code，在一个空的测试文件夹里让它递归删一次，确认被拦下再放心用。

只依赖 Python 3 标准库。钩子只看命令文字：先写进脚本文件再运行的删除，它看不到。备份和版本记录照样要有。

判法只看命令文本，不猜它会删到哪：
- 目标是盘根、用户目录、系统目录（/etc、/usr、/System……）、你填的工作文件夹、.git，
  或者格式化、清盘一类命令：不放行。
- 其余所有递归删除——rm -r、Remove-Item -Recurse、rd /s、del /s、shutil.rmtree、
  git clean -f……：也不放行，让 Claude 把要删的列给你，你自己删。
  唯一例外：每个目标都写成字面路径、而且都在 Claude 自己的临时草稿目录下
  （Windows 的 Temp/claude/，Linux 的 /tmp/claude-<uid>/，macOS 的 /var/folders/…/T/claude…/）。
- 其他命令不表态，照常走权限流程。
第二档原来用的是 ask（弹窗确认）。桌面 App 里实测没弹窗、命令直接跑了，所以改成不放行。
"""

import json
import re
import sys

# 一条子命令的范围：遇到 | ; & 换行就算下一条
SEG = r"[^|;&\n]*"

RECURSIVE = [
    ("rm -r", re.compile(r"(?<![\w-])rm\b" + SEG + r"\s(-[a-zA-Z]*[rR][a-zA-Z]*|--recursive)\b")),
    ("PowerShell 递归删除", re.compile(
        r"(?<![\w-])(remove-item|ri|rm|del|erase|rd|rmdir)\b" + SEG + r"\s-r(e(c(u(r(s(e)?)?)?)?)?)?\b", re.I)),
    ("rd /s", re.compile(r"(?<![\w-])(rd|rmdir)\b" + SEG + r"\s/s\b", re.I)),
    ("del /s", re.compile(r"(?<![\w-])(del|erase)\b" + SEG + r"\s/s\b", re.I)),
    ("shutil.rmtree", re.compile(r"\brmtree\s*\(")),
    ("rimraf", re.compile(r"\brimraf\b")),
    ("Node 递归删除", re.compile(r"\brm(Sync)?\s*\(" + SEG + r"recursive\s*:\s*true")),
    (".NET 递归删除", re.compile(r"Directory\]?::Delete\s*\(|Directory\.Delete\s*\(", re.I)),
    ("git clean", re.compile(r"\bgit\s+clean\b" + SEG + r"\s-[a-zA-Z]*f")),
    # macOS／Linux 的 find 删除：find … -delete、find … -exec rm …
    ("find -delete", re.compile(r"(?<![\w-])find\b" + SEG + r"\s-delete\b")),
    ("find -exec rm", re.compile(r"(?<![\w-])find\b" + SEG + r"\s-(exec|execdir|ok|okdir)\s+(\S*/)?rm\b")),
]

DISK = re.compile(
    r"(?<![\w-])(format\s+[a-z]:|diskpart\b|cipher\s+/w|clear-disk\b|format-volume\b|remove-partition\b|initialize-disk\b)",
    re.I)

# macOS／Linux 的格式化、清盘：dd 写到磁盘设备、mkfs／newfs、diskutil 抹盘
DISK_UNIX = re.compile(
    r"(?<![\w-])dd\b" + SEG + r"\bof=[\"']?(/dev/(?!(null|zero|stdout|stderr|tty|random|urandom)\b|fd/|pts/)|\\\\\.\\physicaldrive)"
    r"|(?<![\w.-])(mkfs|mke2fs|newfs)([._]\w+)?(?![\w-])"
    r"|(?<![\w-])diskutil\s+(apfs\s+)?(erase\w*|zero\w*|randomdisk|secureerase|partitiondisk|reformat|deletecontainer)\b",
    re.I)

# 递归删除的目标若是这些，直接不放行
DANGER = [
    re.compile(r"^[a-z]:[\\/]*\*?$", re.I),                 # C:  C:\  C:/  C:\*
    re.compile(r"^/[a-z]?/*\*?$", re.I),                    # /  /*  /c  /c/  /c/*
    re.compile(r"^~[\\/]*\*?$"),                            # ~  ~/  ~/*
    re.compile(r"^(\$home|\$env:userprofile|\$env:homedrive|%userprofile%|%homedrive%|\$\{?home\}?)[\\/]*\*?$", re.I),
    re.compile(r"^([a-z]:|/[a-z])[\\/]+users[\\/]+[^\\/]+[\\/]*\*?$", re.I),   # 某个用户的整个目录
    re.compile(r"^([a-z]:|/[a-z])[\\/]+users[\\/]*\*?$", re.I),
    re.compile(r"^([a-z]:|/[a-z])[\\/]+windows[\\/]*\*?$", re.I),
    re.compile(r"(^|[\\/])\.git[\\/]*$", re.I),
    re.compile(r"^\.[\\/]*\*?$|^\*$"),                       # .  ./  *  （在哪个目录跑就删哪）
    re.compile(r"^\\\*?$"),                                  # \  \*   当前盘根
]

# Mac / Linux：系统目录、/home 和 /Users 下某个用户的整个目录
DANGER += [
    re.compile(r"^/(home|users)([\\/]+[^\\/]+)?[\\/]*\*?$", re.I),     # /home  /home/someone  /Users/someone
    re.compile(r"^~[\w.-]+[\\/]*\*?$"),                                  # ~someone
    re.compile(r"^(/private)?/(etc|var|tmp)[\\/]*\*?$", re.I),
    re.compile(r"^/(root|usr|bin|sbin|lib|lib32|lib64|opt|boot|dev|proc|sys|srv|mnt|media|snap|run"
               r"|system|library|applications|private|volumes|cores)[\\/]*\*?$", re.I),
    re.compile(r"^/volumes[\\/]+[^\\/]+[\\/]*\*?$", re.I),             # Mac 上某块盘
    re.compile(r"^/usr[\\/]+local[\\/]*\*?$", re.I),
]

# 在这里填你自己的工作文件夹，整个删掉它会被直接拦下。Windows 写法和 Git Bash 写法都填上，例如：
#   PROTECTED_DIRS = ["D:/work/my-project", "/d/work/my-project"]
PROTECTED_DIRS = []
for _p in PROTECTED_DIRS:
    _p = _p.replace("\\", "/").rstrip("/")
    DANGER.append(re.compile("^" + re.escape(_p).replace("/", r"[\\/]+") + r"[\\/]*\*?$", re.I))

# Claude 自己的临时草稿目录：每个目标都写成字面路径且都在这下面，才放行
#   Windows：…/AppData/Local/Temp/claude/…
#   Linux：/tmp/claude-<uid>/…
#   macOS：/private/var/folders/xx/yyyy/T/claude…/…（/var/… 和 /private/tmp/claude-<uid>/… 也认）
SCRATCH = re.compile(
    r"appdata[\\/]+local[\\/]+temp[\\/]+claude[\\/]+\S"
    r"|^(/private)?/tmp/claude(-\d+)?/+[^/\s]"
    r"|^(/private)?/var/folders/[^/\s]+/[^/\s]+/T/claude(-\d+)?/+[^/\s]", re.I)

TOKEN = re.compile(r'"([^"]*)"|\'([^\']*)\'|(\S+)')


def targets(segment):
    out = []
    for m in TOKEN.finditer(segment):
        t = next(g for g in m.groups() if g is not None)
        # 转义坏掉的引号（\"）照样当引号剥掉：10-06 那次就是这样把路径剥成了盘根
        t = t.replace('\\"', '"').strip().strip("\"'").rstrip(",)")
        t = re.sub(r"^\\\\[?.]\\", "", t)  # \\?\C:\… 是 C:\… 的长路径写法，按 C:\… 判
        if t and set(t) <= {"\\"}:
            t = "\\"  # 只剩反斜杠：Windows 下就是当前盘根（10-06 那次 cmd 实际收到的就是它）
        if t:
            out.append(t)
    return out


def classify(command):
    """返回 (decision, reason)；decision 是 None 或 'deny'。"""
    if not command:
        return None, ""
    if DISK.search(command) or DISK_UNIX.search(command):
        return "deny", "格式化或清盘类命令，钩子一律不放行。"
    hits = []
    for name, rx in RECURSIVE:
        for m in rx.finditer(command):
            hits.append((name, m))
    if not hits:
        return None, ""
    in_scratch = True
    for name, m in hits:
        seg_end = re.search(r"[|;&\n]", command[m.start():])
        seg = command[m.start(): m.start() + seg_end.start()] if seg_end else command[m.start():]
        paths = []
        for t in targets(seg)[1:]:
            if name in ("rd /s", "del /s") and re.fullmatch(r"/[a-z]", t, re.I):
                continue  # cmd 的开关 /s /q，不是 Git Bash 的盘符
            if any(rx.search(t) for rx in DANGER):
                return "deny", f"{name}，目标是「{t}」（盘根、用户目录、工作文件夹或 .git），钩子不放行；真要删请用户自己动手。"
            if not t.startswith("-"):
                paths.append(t)
        if (not paths or "$" in seg or "%" in seg or ".." in seg
                or not all(SCRATCH.search(p) for p in paths)):
            in_scratch = False
    if in_scratch and all(n.startswith(("rm -r", "PowerShell", "rd /s", "del /s")) for n, _ in hits):
        return None, ""
    names = "、".join(dict.fromkeys(n for n, _ in hits))
    return "deny", (f"递归删除（{names}），钩子不放行。请把要删的路径和原因列给用户，由用户自己删；"
                    "临时文件请放在 Claude 自己的临时草稿目录下、用字面路径删。")


def main():
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    except ValueError:
        return 0
    command = (data.get("tool_input") or {}).get("command") or ""
    decision, reason = classify(command)
    if decision is None:
        return 0
    out = {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": decision,
        "permissionDecisionReason": "[删除保险] " + reason,
    }}
    sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
