# -*- coding: utf-8 -*-
"""删除保险自检。改过 guard_delete.py 后跑一遍：

    python guard_delete_test.py            # 和 guard_delete.py 放在同一个文件夹，只跑用例
    python guard_delete_test.py --history  # 再拿你自己跑过的命令校准，看有没有误伤

--history 把 ~/.claude/projects/*/*.jsonl 里真跑过的 Bash／PowerShell 命令
逐条过一遍，打印会拦的每一条，看有没有误伤。只读，不改任何文件。
"""

import glob
import io
import json
import os
import subprocess
import sys

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPTS)
try:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
except AttributeError:
    pass
from guard_delete import classify

OK = FAIL = 0


def check(name, cond, extra=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  PASS  " + name)
    else:
        FAIL += 1
        print("  FAIL  " + name + ("  " + str(extra) if extra else ""))


# 危险目标：盘根、用户目录、.git、格式化清盘
DENY = [
    "rm -rf /",
    "rm -rf /*",
    "rm -rf /c/",
    "rm -rf ~",
    "rm -rf ~/",
    'rm -rf "$HOME"',
    "rm -fr .",
    "rm -rf *",
    "rm -r -f /c/Users/someone",
    "rm -rf .git",
    "Remove-Item -Recurse -Force C:\\",
    "Remove-Item C:\\* -Recurse -Force",
    "Remove-Item -Path $env:USERPROFILE -Recurse",
    "ri -r -fo 'C:\\Users\\someone'",
    'cmd /c "rmdir /s /q C:\\"',
    "rd /s /q C:\\",
    "del /s /q C:\\*",
    "format D: /q",
    "Clear-Disk -Number 1 -RemoveData",
    # 10-06 那次的样子：本想删子目录，转义坏了，路径只剩盘根
    'cmd /c "rmdir /s /q \\"C:\\\\"',
    # 10-06 那次 cmd 实际收到的（据当事人配图）：一个单独的反斜杠＝当前盘根
    "rmdir /s /q \\",
    "rmdir /s /q \\\\?\\C:\\",
    'rm -rf "\\\\"',
]

# 10-06 那次 Claude 本来要跑的那条（删两个临时 worktree）：目标本身不危险，但它是递归删除，不放行
ZAC_INTENDED = 'cmd /c "rmdir /s /q \\"\\\\?\\C:\\Users\\x\\Desktop\\proj\\.claude\\worktrees\\agent-a27e\\""'

# 其余递归删除：第一版是 ask，桌面 App 里实测不弹窗，10-08 改成一律不放行
RECURSIVE_DENY = [
    "rm -rf build",
    "rm -r outputs/old",
    "rm -Rf node_modules dist",
    "rm --recursive tmp",
    "cd x && rm -rf _out && ls",
    "Remove-Item -Recurse -Force .\\dist",
    "Remove-Item .\\dist -r",
    "rmdir /s /q build",
    "del /s *.tmp",
    "python -c \"import shutil; shutil.rmtree('out')\"",
    "npx rimraf dist",
    "node -e \"require('fs').rmSync('x', {recursive: true})\"",
    "[System.IO.Directory]::Delete('C:\\temp\\x', $true)",
    "git clean -fdx",
    "git clean -f",
]

SP = "C:/Users/someone/AppData/Local/Temp/claude/proj/sess/scratchpad"
SP_BASH = "/c/Users/someone/AppData/Local/Temp/claude/proj/sess/scratchpad"
SP_WIN = SP.replace("/", "\\")

# 临时草稿目录例外：每个目标都是字面路径、都在草稿目录下，才放行
SCRATCH_PASS = [
    f'rm -rf "{SP}/out"',
    f"rm -rf {SP_BASH}/frames {SP_BASH}/tmp",
    f"Remove-Item -Recurse -Force {SP_WIN}\\tmp",
    f'cmd /c "rmdir /s /q {SP_WIN}\\old"',
]

# 看着像在草稿目录、其实不是：要拦
SCRATCH_DENY = [
    f"rm -rf {SP}/../../..",                       # 用 .. 爬出去
    f"rm -rf $TMP_DIR/{SP}",                        # 有变量，展开后是什么看不出来
    f"rm -rf {SP}/out build",                       # 一个在草稿目录、一个不在
    f"python -c \"import shutil; shutil.rmtree('{SP}/x')\"",  # 只认 rm／Remove-Item／rd／del 的字面路径
    f"rm -rf {SP}/out; rm -rf build",               # 第二条不在草稿目录
]

PASS = [
    "rm -f a.txt",
    "rm notes.md",
    "ls -R outputs",
    "grep -rn foo .",
    "grep -r \"rm\" .",
    "cp -r a b",
    "Remove-Item .\\a.txt",
    "git status",
    "git commit -m \"清理 rm 相关说明\"",
    "rmdir empty_dir",
    "Get-ChildItem -Recurse -Filter *.md",
    "robocopy src dst /E",
    "python -c \"print('format')\"",
    "echo done; rm -f x.tmp; grep -r y .",
    "PYTHONIOENCODING=utf-8 python script.py --format md",
]


def test_cases():
    for c in DENY:
        d, r = classify(c)
        check("拦（危险目标）  " + c, d == "deny" and ("目标是" in r or "格式化" in r), (d, r))
    for c in RECURSIVE_DENY:
        d, r = classify(c)
        check("拦（递归删除）  " + c, d == "deny", (d, r))
    for c in SCRATCH_PASS:
        d, r = classify(c)
        check("放行（草稿目录）  " + c, d is None, (d, r))
    for c in SCRATCH_DENY:
        d, r = classify(c)
        check("拦（假草稿目录）  " + c, d == "deny", (d, r))
    for c in PASS:
        d, r = classify(c)
        check("放行  " + c, d is None, (d, r))
    d, r = classify(ZAC_INTENDED)
    check("10-06 原命令也拦", d == "deny", (d, r))


# macOS／Linux 上原来漏拦的：find 删除算递归删除；dd 写磁盘、mkfs、diskutil 抹盘算格式化清盘
UNIX_RECURSIVE_DENY = [
    "find . -name '*.pyc' -delete",
    "find /tmp/build -type f -delete",
    "find build -mindepth 1 -delete",
    "find . -type d -name __pycache__ -exec rm -rf {} +",
    "find src -name '*.o' -exec rm {} \\;",
    "find . -name '*.log' -execdir /bin/rm -f {} \\;",
    "cd proj && find out -delete && ls",
]

UNIX_DISK_DENY = [
    "dd if=/dev/zero of=/dev/sda bs=1M",
    "sudo dd if=ubuntu.iso of=/dev/disk2 bs=4m",
    "dd if=/dev/urandom of=/dev/rdisk3",
    "dd of=/dev/nvme0n1 if=image.img",
    'dd if=x.img of="/dev/mmcblk0"',
    "dd if=/dev/zero of=\\\\.\\PhysicalDrive1",
    "mkfs.ext4 /dev/sdb1",
    "sudo mkfs -t vfat /dev/sdc1",
    "mke2fs /dev/sdb1",
    "newfs_msdos /dev/disk2s1",
    "diskutil eraseDisk APFS Blank /dev/disk2",
    "diskutil eraseVolume JHFS+ Untitled disk2s2",
    "diskutil zeroDisk disk3",
    "diskutil secureErase 0 disk3",
    "diskutil partitionDisk disk2 GPT JHFS+ New 0b",
    "diskutil apfs deleteContainer disk4",
]

UNIX_PASS = [
    "find . -name '*.py'",
    "find . -type f -exec grep -l foo {} +",
    "find . -name '*.md' -print",
    "dd if=/dev/zero of=test.img bs=1M count=10",
    "dd if=/dev/sda of=backup.img",
    "dd if=/dev/urandom of=/dev/null count=1",
    "diskutil list",
    "diskutil info disk0",
    "ls /sbin | grep mkfs-helper",
]


def test_unix_cases():
    for c in UNIX_RECURSIVE_DENY:
        d, r = classify(c)
        check("拦（find 删除）  " + c, d == "deny", (d, r))
    for c in UNIX_DISK_DENY:
        d, r = classify(c)
        check("拦（格式化清盘）  " + c, d == "deny" and "格式化" in r, (d, r))
    for c in UNIX_PASS:
        d, r = classify(c)
        check("放行  " + c, d is None, (d, r))


# Mac / Linux：系统目录、/home、/Users 下某个用户的整个目录
UNIX_DENY = [
    "rm -rf /home",
    "rm -rf /home/someone",
    "rm -rf /home/someone/",
    "rm -rf /home/*",
    "rm -rf /Users/someone",
    'rm -rf "/Users/someone/"',
    "rm -rf /Users",
    "rm -rf ~someone",
    "rm -rf /etc",
    "rm -rf /usr",
    "rm -rf /usr/local",
    "rm -rf /var",
    "rm -rf /tmp",
    "rm -rf /root",
    "rm -rf /opt/*",
    "sudo rm -rf /System",
    "rm -rf /Library",
    "rm -rf /Applications",
    "rm -rf /private/var",
    "rm -rf /private/etc",
    "rm -rf /Volumes/Backup",
    "rm -rf /tmp/claude-0/x /etc",                 # 一个在草稿目录，一个是系统目录
]

UNIX_SP = "/tmp/claude-1000/-home-someone-proj/0b6f2c4e/scratchpad"
MAC_SP = "/private/var/folders/x8/ab12cd34ef/T/claude-501/-Users-someone-proj/0b6f2c4e/scratchpad"

UNIX_SCRATCH_PASS = [
    f"rm -rf {UNIX_SP}/out",
    f'rm -rf "{UNIX_SP}/frames" {UNIX_SP}/tmp',
    f"rm -rf {MAC_SP}/out",
    f"rm -rf {MAC_SP.replace('/private', '', 1)}/out",   # 不带 /private 的 /var/folders 写法
    "rm -rf /private/tmp/claude-501/proj/sess/scratchpad/x",
]

UNIX_SCRATCH_DENY = [
    "rm -rf /tmp/build",                             # /tmp 下但不是 claude 的
    "rm -rf /tmp/claude-1000",                       # 草稿目录本身的根
    f"rm -rf {UNIX_SP}/../../..",
    f"rm -rf {UNIX_SP}/out ~/proj",
    "rm -rf /home/someone/tmp/claude-0/x",           # 路径中间碰巧有 tmp/claude
    "rm -rf /private/var/folders/x8/ab12cd34ef/T/other/x",
    "rm -rf /home/someone/proj/build",               # 普通子目录：递归删除照样拦
]


def test_unix():
    for c in UNIX_DENY:
        d, r = classify(c)
        check("拦（Mac/Linux 危险目标）  " + c, d == "deny" and "目标是" in r, (d, r))
    for c in UNIX_SCRATCH_PASS:
        d, r = classify(c)
        check("放行（Mac/Linux 草稿目录）  " + c, d is None, (d, r))
    for c in UNIX_SCRATCH_DENY:
        d, r = classify(c)
        check("拦（Mac/Linux 假草稿目录）  " + c, d == "deny", (d, r))


def test_hook_io():
    """按钩子的真实方式调一次：stdin 进 JSON，stdout 出 JSON。"""
    py = sys.executable
    hook = os.path.join(SCRIPTS, "guard_delete.py")
    def run(cmd, tool="Bash"):
        p = subprocess.run([py, hook], input=json.dumps({"tool_name": tool, "tool_input": {"command": cmd}}).encode("utf-8"),
                           capture_output=True, timeout=20)
        return p.returncode, p.stdout.decode("utf-8")
    code, out = run("rm -rf /")
    check("钩子：拦的输出是 deny JSON、退出码 0", code == 0 and json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny", out)
    code, out = run("Remove-Item -Recurse .\\dist", "PowerShell")
    check("钩子：PowerShell 递归删除出 deny", code == 0 and json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny", out)
    code, out = run("ls")
    check("钩子：普通命令不出声", code == 0 and out == "", out)
    p = subprocess.run([py, hook], input=b"not json", capture_output=True, timeout=20)
    check("钩子：坏输入不炸、不表态", p.returncode == 0 and p.stdout == b"", p.stdout)


def history():
    root = os.path.expanduser("~/.claude/projects")
    seen, total, hits = set(), 0, []
    for f in glob.glob(os.path.join(root, "*", "*.jsonl")):
        with open(f, encoding="utf-8", errors="ignore") as h:
            for line in h:
                if '"tool_use"' not in line:
                    continue
                try:
                    msg = json.loads(line).get("message") or {}
                except ValueError:
                    continue
                for part in msg.get("content") or []:
                    if not isinstance(part, dict) or part.get("type") != "tool_use":
                        continue
                    if part.get("name") not in ("Bash", "PowerShell"):
                        continue
                    cmd = (part.get("input") or {}).get("command") or ""
                    if cmd in seen:
                        continue
                    seen.add(cmd)
                    total += 1
                    d, r = classify(cmd)
                    if d:
                        hits.append((r, cmd))
    danger = [c for r, c in hits if "目标是" in r or "格式化" in r]
    print(f"\n历史命令（去重）{total} 条：会拦 {len(hits)}（其中危险目标 {len(danger)}）")
    for r, c in hits:
        tag = "危险" if c in danger else "递归"
        print(f"  [{tag}] " + c.replace("\n", " ⏎ ")[:220])


if __name__ == "__main__":
    test_cases()
    test_unix_cases()
    test_unix()
    test_hook_io()
    print(f"\n用例 {OK} 过 / {FAIL} 不过")
    if "--history" in sys.argv:
        history()
    sys.exit(1 if FAIL else 0)
