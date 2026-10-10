# -*- coding: utf-8 -*-
"""安装器自检。在临时文件夹里装、卸，不碰你真正的 ~/.claude：

    python install_test.py
"""

import glob
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
try:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
except AttributeError:
    pass

OK = FAIL = 0


def check(name, cond, extra=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  PASS  " + name)
    else:
        FAIL += 1
        print("  FAIL  " + name + ("  " + str(extra) if extra else ""))


def run(cfg, *args):
    p = subprocess.run([sys.executable, os.path.join(HERE, "install.py"), "--config-dir", cfg] + list(args),
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    return p.returncode, p.stdout.decode("utf-8", "replace")


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def ours(settings):
    return [h for g in settings.get("hooks", {}).get("PreToolUse", [])
            for h in g.get("hooks", []) if "guard_delete.py" in h.get("command", "")]


def hook_says(cfg, cmd):
    """按 settings.json 里写的命令真跑一次钩子。"""
    command = ours(read_json(os.path.join(cfg, "settings.json")))[0]["command"]
    p = subprocess.run(command, shell=True, timeout=30,
                       input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}).encode("utf-8"),
                       stdout=subprocess.PIPE)
    out = p.stdout.decode("utf-8")
    return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else None


def fresh():
    return tempfile.mkdtemp(prefix="guard install test ")  # 带空格，顺便测引号


def test_fresh_install():
    cfg = fresh()
    code, out = run(cfg)
    check("新装：退出码 0", code == 0, out)
    check("新装：钩子文件到位", os.path.isfile(os.path.join(cfg, "hooks", "guard_delete.py")))
    s = read_json(os.path.join(cfg, "settings.json"))
    check("新装：settings 里有一个钩子，matcher 对", len(ours(s)) == 1
          and s["hooks"]["PreToolUse"][0]["matcher"] == "Bash|PowerShell", s)
    check("新装：按 settings 里的命令跑，rm -rf / 被拦", hook_says(cfg, "rm -rf /") == "deny")
    check("新装：按 settings 里的命令跑，ls 不表态", hook_says(cfg, "ls") is None)
    check("新装：没有原设置就不留备份", not glob.glob(os.path.join(cfg, "settings.json.bak-*")))
    shutil.rmtree(cfg)


def test_merge_keeps_others():
    cfg = fresh()
    other = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo other"}]}
    before = {"model": "opus", "permissions": {"allow": ["Bash(ls:*)"]},
              "hooks": {"PreToolUse": [other], "Stop": [{"hooks": [{"type": "command", "command": "echo stop"}]}]}}
    path = os.path.join(cfg, "settings.json")
    with open(path, "w", encoding="utf-8-sig") as f:  # 带 BOM，Windows 记事本存的就是这样
        json.dump(before, f)
    code, out = run(cfg)
    s = read_json(path)
    check("合并：退出码 0", code == 0, out)
    check("合并：别的设置原样", s["model"] == "opus" and s["permissions"] == before["permissions"]
          and s["hooks"]["Stop"] == before["hooks"]["Stop"], s)
    check("合并：别的 PreToolUse 钩子还在、在前面", s["hooks"]["PreToolUse"][0] == other, s)
    check("合并：加了一个删除保险钩子", len(ours(s)) == 1, s)
    check("合并：原文件留了备份", len(glob.glob(path + ".bak-*")) == 1)

    run(cfg)
    s = read_json(path)
    check("重装：还是只有一个删除保险钩子", len(ours(s)) == 1 and s["hooks"]["PreToolUse"][0] == other, s)

    code, out = run(cfg, "--uninstall")
    s = read_json(path)
    check("卸载：退出码 0", code == 0, out)
    check("卸载：删除保险钩子没了，别的都在", not ours(s) and s["hooks"]["PreToolUse"] == [other]
          and s["model"] == "opus" and s["hooks"]["Stop"] == before["hooks"]["Stop"], s)
    check("卸载：钩子文件删了", not os.path.exists(os.path.join(cfg, "hooks", "guard_delete.py")))
    shutil.rmtree(cfg)


def test_uninstall_cleans_empty():
    cfg = fresh()
    path = os.path.join(cfg, "settings.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"model": "opus"}, f)
    run(cfg)
    run(cfg, "--uninstall")
    check("卸载：只剩空壳的 hooks 一并清掉", read_json(path) == {"model": "opus"}, read_json(path))
    code, out = run(cfg, "--uninstall")
    check("卸载：没装也能卸，不报错", code == 0, out)
    shutil.rmtree(cfg)


def test_shared_group():
    """删除保险和别的钩子挤在同一组里：卸载只摘自己。"""
    cfg = fresh()
    path = os.path.join(cfg, "settings.json")
    run(cfg)
    s = read_json(path)
    s["hooks"]["PreToolUse"][0]["hooks"].append({"type": "command", "command": "echo mine"})
    with open(path, "w", encoding="utf-8") as f:
        json.dump(s, f)
    run(cfg, "--uninstall")
    s = read_json(path)
    check("同组：卸载只摘删除保险，同组别的钩子留着",
          s["hooks"]["PreToolUse"] == [{"matcher": "Bash|PowerShell",
                                         "hooks": [{"type": "command", "command": "echo mine"}]}], s)
    shutil.rmtree(cfg)


def test_bad_json_untouched():
    cfg = fresh()
    path = os.path.join(cfg, "settings.json")
    bad = b'{"model": "opus",, }'
    with open(path, "wb") as f:
        f.write(bad)
    code, out = run(cfg)
    with open(path, "rb") as f:
        after = f.read()
    check("坏 JSON：报错退出", code != 0 and "JSON" in out, out)
    check("坏 JSON：原文件一字不改", after == bad)
    check("坏 JSON：钩子文件也没放", not os.path.exists(os.path.join(cfg, "hooks", "guard_delete.py")))
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"hooks": []}, f)
    code, out = run(cfg)
    check("hooks 不是 {…}：报错退出", code != 0, out)
    shutil.rmtree(cfg)


def test_protect_carried():
    """装过的那份里填了工作文件夹，重装要保留。旧名 PROTECT、新名 PROTECTED_DIRS 都要认。"""
    with open(os.path.join(HERE, "guard_delete.py"), encoding="utf-8") as f:
        new_name = "PROTECTED_DIRS" if re.search(r"^PROTECTED_DIRS\s*=", f.read(), re.M) else "PROTECT"
    dirs = '["D:/work/proj", "/d/work/proj"]'
    for old_name in ("PROTECTED_DIRS", "PROTECT"):
        cfg = fresh()
        run(cfg)
        hook = os.path.join(cfg, "hooks", "guard_delete.py")
        with open(hook, encoding="utf-8") as f:
            src = f.read()
        src = re.sub(r"^(PROTECTED_DIRS|PROTECT)\s*=\s*\[\s*\]", old_name + " = " + dirs, src, count=1, flags=re.M)
        with open(hook, "w", encoding="utf-8") as f:
            f.write(src)
        code, out = run(cfg)
        with open(hook, encoding="utf-8") as f:
            now = f.read()
        tag = "（已装的叫 %s）" % old_name
        check("重装：填的工作文件夹保留" + tag, code == 0 and (new_name + " = " + dirs) in now, out)
        check("重装：保留下来的工作文件夹真生效" + tag, hook_says(cfg, "rm -rf /d/work/proj") == "deny")
        check("重装：改过的旧钩子留了备份" + tag, len(glob.glob(hook + ".bak-*")) == 1)
        shutil.rmtree(cfg)


def test_install_sh():
    if os.name == "nt" or not shutil.which("sh"):
        print("  SKIP  install.sh（这台机器没有 sh）")
        return
    cfg = fresh()
    env = dict(os.environ, GUARD_DELETE_SRC=HERE, CLAUDE_CONFIG_DIR=cfg)
    p = subprocess.run(["sh", os.path.join(HERE, "install.sh")], env=env, timeout=60,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    check("install.sh：装上", p.returncode == 0 and len(ours(read_json(os.path.join(cfg, "settings.json")))) == 1,
          p.stdout.decode("utf-8", "replace"))
    p = subprocess.run(["sh", os.path.join(HERE, "install.sh"), "--uninstall"], env=env, timeout=60,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    check("install.sh：卸掉", p.returncode == 0 and not os.path.exists(os.path.join(cfg, "hooks", "guard_delete.py")),
          p.stdout.decode("utf-8", "replace"))
    # 找不到 Python 要大声报错
    p = subprocess.run(["/bin/sh", os.path.join(HERE, "install.sh")], timeout=60,
                       env=dict(env, PATH="/nonexistent"), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = p.stdout.decode("utf-8", "replace")
    check("install.sh：没有 Python 就报错退出", p.returncode != 0 and "No working Python" in out, out)
    shutil.rmtree(cfg)


def test_ps1_ascii():
    with open(os.path.join(HERE, "install.ps1"), "rb") as f:
        data = f.read()
    check("install.ps1 全是 ASCII（PowerShell 5.1 不会读串）", all(b < 128 for b in data))


if __name__ == "__main__":
    test_fresh_install()
    test_merge_keeps_others()
    test_uninstall_cleans_empty()
    test_shared_group()
    test_bad_json_untouched()
    test_protect_carried()
    test_install_sh()
    test_ps1_ascii()
    print(f"\n安装器用例 {OK} 过 / {FAIL} 不过")
    sys.exit(1 if FAIL else 0)
