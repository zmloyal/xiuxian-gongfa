# -*- coding: utf-8 -*-
"""识海自检（体检的可复跑版）：数据、检索、工具、备份，全过 = exit 0。

用法：python tools/selftest.py
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
HS = os.path.join(ROOT, "tools", "haishi.py")
MOM = os.path.join(ROOT, "识海")

# 自检不该改被测的东西：先把会被 hits/audit 写脏的文件存起来，跑完原样还回去
_SNAP = tempfile.mkdtemp(prefix="haishi-selftest-")
_kept = [("memories", os.path.join(MOM, "memories")),
         ("情绪.jsonl", os.path.join(MOM, "情绪.jsonl")),
         ("audit.md", os.path.join(MOM, "audit.md"))]


def _snapshot() -> None:
    for name, src in _kept:
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(_SNAP, name))
        elif os.path.exists(src):
            shutil.copy2(src, os.path.join(_SNAP, name))


def _restore() -> None:
    for name, dst in _kept:
        src = os.path.join(_SNAP, name)
        if os.path.isdir(src):
            if os.path.isdir(dst):
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
        elif os.path.exists(src):
            shutil.copy2(src, dst)
    shutil.rmtree(_SNAP, ignore_errors=True)


_fail: list[str] = []
_pass = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global _pass
    if cond:
        _pass += 1
        print(f"  ✓ {name}" + (f"  {detail}" if detail else ""))
    else:
        _fail.append(name)
        print(f"  ✗ {name}" + (f"  {detail}" if detail else ""))


def run(*args: str) -> tuple[int, str]:
    p = subprocess.run([PY, HS, *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    return p.returncode, (p.stdout or "") + (p.stderr or "")


_snapshot()
print("一、数据")
files = sorted(glob.glob(os.path.join(MOM, "memories", "*.jsonc")))
ms: list[dict] = []
bad: list[str] = []
for p in files:
    stem = os.path.basename(p)[:-6]
    try:
        m = json.loads(open(p, encoding="utf-8").read())
    except Exception as e:
        bad.append(f"{stem} JSON 坏: {e}")
        continue
    if m.get("id") != stem:
        bad.append(f"{stem} id 不一致")
    if not isinstance(m.get("cues"), list) or not m.get("text"):
        bad.append(f"{stem} 缺 text/cues")
    ms.append(m)
ids = {m.get("id") for m in ms}
dangling = [i for m in ms for i in (m.get("links") or [])
            if i not in ids] + [m.get("superseded_by") for m in ms
                                if m.get("superseded_by") and m.get("superseded_by") not in ids]
ok("记忆文件全合法", not bad, f"{len(files)} 条" if not bad else str(bad[:3]))
ok("无悬空引用", not dangling, str(dangling[:3]) if dangling else "")
ok("分层值合法", all(m.get("layer") in {"水面", "浅滩", "浅水", "深水", "海底"} for m in ms))
idx = os.path.join(MOM, "index.md")
ok("索引存在且 ≤25KB", os.path.exists(idx) and os.path.getsize(idx) <= 25600,
   f"{os.path.getsize(idx)}B" if os.path.exists(idx) else "缺")
mom_txt = open(os.path.join(MOM, "此刻.md"), encoding="utf-8").read()
ok("此刻 ≤200 字", len(mom_txt.strip()) <= 200, f"{len(mom_txt.strip())} 字")
ok("核心十条在", os.path.exists(os.path.join(MOM, "核心.md")))

print("二、检索")
rc, out = run("search", "删文件前干什么")
ok("正例：删文件 → 七魄口令", rc == 0 and "七魄口令" in out)
rc, out = run("search", "记错了怎么改")
ok("正例：记错了 → supersede", rc == 0 and "supersede" in out)
rc, out = run("search", "三魂分别是什么")
ok("正例：三魂", rc == 0 and "三魂" in out)
rc, out = run("search", "鸟是怎么飞的")
ok("负例：无关问题空手", "没捞到" in out, out.strip().splitlines()[0] if out.strip() else "")
rc, out = run("search", "会议纪要怎么写")
ok("负例：不存在的东西空手", "没捞到" in out)
if os.path.exists(os.path.join(MOM, "memories", "md7cffa82.jsonc")):
    rc, out = run("search", "记忆星图")
    ok("旧说法默认沉底", "[海底]" not in out and "md7cffa82" not in out, "只有 --all 才见")
    rc, out = run("search", "记忆星图", "--all")
    ok("--all 能捞出旧说法", "记忆星图" in out)
else:
    rc, out = run("search", "口令表", "--all")
    ok("--all 能捞出沉底的旧版", "[海底]" in out, "出厂环境看示例旧版")

print("三、工具")
rc, out = run("guard", "--cmd", "rm -rf /tmp/xxx")
ok("防：rm -rf 被拦 exit 2", rc == 2, out.strip().splitlines()[0] if out.strip() else "")
rc, out = run("guard", "--cmd", "ls -la")
ok("防：安全命令放行 exit 0", rc == 0)
rc, out = run("audit", "--files", "tools/haishi.py")
ok("盯：文件在位 exit 0", rc == 0)
rc, out = run("audit", "--files", "tools/不存在的文件.py")
ok("盯：缺文件 exit 1", rc == 1)
rc, out = run("tidy")
ok("清：默认预演不删", rc in (0, 1) and "预演" in out or "--yes" in out)
ok("清：报得出三样（垃圾/快照/过时）", all(k in out for k in ("垃圾", "过期快照", "过时记忆")))
ok("清：隐患只报告不删", "隐患" in out or "重复" in out, "（本机没有凭据文件也算过）" if "隐患" not in out else "")
n_before = len(glob.glob(os.path.join(MOM, "memories", "*.jsonc")))
rc, out = run("tidy", "--days", "0")
n_after = len(glob.glob(os.path.join(MOM, "memories", "*.jsonc")))
ok("清：预演不动记忆（--days 0 也不吐）", rc == 0 and n_before == n_after, f"{n_before} 条")
rc, out = run("wake")
ok("起：wake 能唤醒", rc == 0 and "此刻" in out)
rc, out = run("feel", "--what", "喜", "--why", "自检通过")
ok("情：feel 三件套", rc == 0 and "判定" in out and "调制" in out and "否决" in out)
rc, out = run("feel", "--what", "怒", "--why", "被糊弄")
ok("情：怒有红线", rc == 0 and "不许" in out)

print("四、备份")
zips = sorted(glob.glob(os.path.join(MOM, "backups", "haishi-*.zip")))
ok("有备份", bool(zips), os.path.basename(zips[-1]) if zips else "无")
if zips:
    with zipfile.ZipFile(zips[-1]) as z:
        names = z.namelist()
        ok("备份可读且完整", z.testzip() is None, f"{len(names)} 条目")
        ok("备份含记忆", any(n.startswith("memories/") for n in names))
        ok("备份含本体工具", "tools/haishi.py" in names)

_restore()
print()
print(f"结果：{_pass} 过 / {len(_fail)} 不过")
if _fail:
    print("不过的项：" + "；".join(_fail))
sys.exit(1 if _fail else 0)
