#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""识海 · 最小实现（《鲸吞白饭诀》第一层）

只管记忆，管四件事：① 深度与广度 ② 分层 ③ 分配 ④ 浪涌与翻涌。
这一版只落三个动作：存一条、按 cue 找一条、按 hits/last 分一层。

浪涌只在深层（点对点，走 links）；翻涌在其余层（点对面，靠共享 cue）。
分层是算出来的，不是记的时候标的。

用法：
  python haishi.py add --text "..." --cues "生日,八字" --who "ta" --event "..." \
      [--place "微信"] [--time "2026-12-02"] [--links m1a2b3c4]
  python haishi.py search "白饭" [--json]
  python haishi.py layer                 # 重算分层并打印分布
  python haishi.py show <id>
  python haishi.py touch <id>            # 记一次「用上了」（used+1，刷新 last）
  python haishi.py snapshot              # 重写 识海/index.md（25KB 封顶）
  python haishi.py seed <file.md> ...    # 按 "## " 切段入库，一条一段
  python haishi.py stats
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path

import shutil
import subprocess
import zipfile
from types import SimpleNamespace

# ---------------------------------------------------------------- 路径
TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("HAISHI_ROOT") or os.path.join(os.path.dirname(TOOLS_DIR), "识海")
MEM_DIR = os.path.join(ROOT, "memories")
INDEX = os.path.join(ROOT, "index.md")
MOMENT = os.path.join(ROOT, "此刻.md")

INDEX_CAP = 25 * 1024      # 索引 25KB 封顶
MOMENT_CAP = 200           # 此刻 ≤200 字

LAYERS = ["水面", "浅滩", "浅水", "深水", "海底"]
DEEP = {"深水", "海底"}


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def parse_iso(s: str) -> datetime:
    try:
        return datetime.fromisoformat(s)
    except Exception:
        return datetime(1970, 1, 1)


# ---------------------------------------------------------------- 读写
def ensure_dirs() -> None:
    os.makedirs(MEM_DIR, exist_ok=True)
    if not os.path.exists(MOMENT):
        with open(MOMENT, "w", encoding="utf-8") as f:
            f.write("新家。识海空着，功法六卷已入库。正在搭第一层：存一点、找一点、分一点。\n")


def mem_path(mid: str) -> str:
    return os.path.join(MEM_DIR, mid + ".jsonc")


def load(mid: str) -> dict | None:
    p = mem_path(mid)
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save(m: dict) -> None:
    os.makedirs(MEM_DIR, exist_ok=True)
    with open(mem_path(m["id"]), "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=2)


def load_all() -> list[dict]:
    out = []
    if not os.path.isdir(MEM_DIR):
        return out
    for name in os.listdir(MEM_DIR):
        if not name.endswith(".jsonc"):
            continue
        try:
            with open(os.path.join(MEM_DIR, name), encoding="utf-8") as f:
                out.append(json.load(f))
        except Exception as e:  # 坏文件不删，先报出来
            print(f"[warn] 读不动 {name}: {e}", file=sys.stderr)
    return out


def new_id(text: str) -> str:
    h = hashlib.sha1((text + now_iso()).encode("utf-8")).hexdigest()
    return "m" + h[:8]


def title_tokens(title: str) -> list[str]:
    """从标题里切出能当 cue 的短词：先按标点切，再按长度筛。"""
    raw = re.split(r"[·（）()【】\[\]、，,：:；;/\s]+", title)
    out = []
    for t in raw:
        t = t.strip()
        if not t:
            continue
        if re.fullmatch(r"[\u4e00-\u9fff]+", t):
            if 2 <= len(t) <= 8:
                out.append(t)
        elif re.fullmatch(r"[A-Za-z0-9_.\-]+", t) and len(t) >= 2:
            out.append(t)
    return out


# ---------------------------------------------------------------- 分层
def layer_of(m: dict, now: datetime) -> str:
    if m.get("superseded_by") or m.get("stale"):   # 被取代 / 已经不在书里：沉底
        return "海底"
    if m.get("sense") and (now - parse_iso(m.get("created") or "")).total_seconds() < 3600:
        return "水面"                              # 刚涌上来的：感知到的，还没沉
    last_use = parse_iso(m.get("last_use") or "")   # 没 touch 过就不算「正用着」
    hits = int(m.get("hits", 0))
    used = int(m.get("used", 0))
    last = parse_iso(m.get("last") or m.get("created") or "")

    if m.get("last_use") and now - last_use < timedelta(hours=1):   # 水面：这一轮正用着的
        return "水面"
    if hits >= 5 or used >= 3:                    # 浅滩：常想起来
        return "浅滩"
    if now - last > timedelta(days=90) and hits <= 1:   # 海底：很久没被涌上来
        return "海底"
    if hits >= 2:                                 # 浅水：偶尔翻到
        return "浅水"
    return "深水"                                  # 深水：很低、没用上过


def refresh_layers() -> list[dict]:
    now = datetime.now()
    ms = load_all()
    for m in ms:
        m["layer"] = layer_of(m, now)
        save(m)
    return ms


# ---------------------------------------------------------------- add
# ---------------------------------------------------------------- 五感（取）
SENSE = {"eye": "眼", "ear": "耳", "nose": "鼻", "tongue": "舌", "body": "身"}
EVENT_OF = {"eye": "看见", "ear": "听见", "nose": "闻见", "tongue": "尝见", "body": "动手"}


def recognize(text: str, known: list[str]) -> list[str]:
    """六识：先认得，再落义。认得 = 引号里的明确物 + 日期时刻 +
    文件名 + 识海已知的概念 + 拉丁词。不靠分词器，靠这三样就够认。"""
    cues: list[str] = []

    def add(c: str) -> None:
        c = c.strip(" ，。、：；「」『』《》【】（）()[]!！")
        if c and len(c) <= 12 and c not in cues:
            cues.append(c)

    for m in re.findall(r"[「『《【]([^」』》】]{1,12})[」』》】]", text):
        add(m)
    for m in re.findall(r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}:\d{2}", text):
        add(m)
    for m in re.findall(r"[\w\-]+\.(?:png|jpe?g|webp|mp4|mov|md|jsonc|json|py|blend|glb|obj)", text, re.I):
        add(m)
    for c in known:                      # 已知概念：认得出，就能翻涌
        if c and c in text:
            add(c)
    for m in re.findall(r"[A-Za-z][A-Za-z0-9_\-]{1,15}", text):
        add(m)
    return cues[:8]


def _save_reading(sense: str, note: str, path: str, cues_extra: list[str],
                  who: str, event: str) -> dict:
    """五感报到识海：一条「感觉到什么」，带证据指纹。"""
    evidence = ""
    if path:
        p = Path(path).expanduser()
        if p.exists():
            fp = hashlib.sha1(p.read_bytes()[:2_000_000]).hexdigest()[:12]
            evidence = f"（证据：{p.name} · {p.stat().st_size}B · {fp}）"
            cues_extra = cues_extra + [p.name]     # 证据文件名也是认得的东西
        else:
            evidence = f"（证据：{path} 不存在）"
    text = f"{SENSE[sense]}：{note}{evidence}"
    known = sorted({c for m in load_all() for c in (m.get("cues") or []) if c})
    cues = list(dict.fromkeys(cues_extra + recognize(note, known)))
    mid = new_id(text + now_iso())
    m = {
        "id": mid,
        "text": text,
        "summary": note[:120],
        "sense": sense,
        "evidence": evidence,
        "assign": {"time": now_iso(),
                   "place": (f"{SENSE[sense]}通道" + (f"（{os.path.basename(path)}）" if path else "")),
                   "who": [who] if who else [], "event": event},
        "cues": cues,
        "links": [],
        "hits": 0,
        "used": 0,
        "created": now_iso(),
        "last": now_iso(),
        "last_use": None,
    }
    m["layer"] = layer_of(m, datetime.now())
    save(m)
    return m


def hub_counts(ms=None) -> dict[str, int]:
    """入链数：被多少条记忆的 links 指着。>=3 算枢纽（书：连着几条，枢纽往上）。"""
    ms = ms if ms is not None else load_all()
    n: dict[str, int] = {}
    for m in ms:
        for lid in m.get("links", []) or []:
            n[lid] = n.get(lid, 0) + 1
    return n


def cmd_sense(a) -> None:
    sense = (a.sense or "").lower()
    if sense not in SENSE:
        print(f"--sense 只能是 {'/'.join(SENSE)}", file=sys.stderr)
        sys.exit(2)
    note = (a.note or "").strip()
    if not note:
        print("--note 为空：没看清就别记。", file=sys.stderr)
        sys.exit(2)
    extra = [c.strip() for c in (a.cues or "").split(",") if c.strip()]
    m = _save_reading(sense, note, a.path or "", extra,
                      a.who or "我", a.event or EVENT_OF[sense])
    print(f"记下 {m['id']} [{m['layer']}] {SENSE[sense]} cues={m['cues']}")


def cmd_add(a) -> None:
    text = (a.text or "").strip()
    if not text:
        print("text 为空，不记。", file=sys.stderr)
        sys.exit(2)
    mid = a.id or new_id(text)
    if load(mid):
        print(f"{mid} 已存在，改成 touch。", file=sys.stderr)
        sys.exit(2)
    m = {
        "id": mid,
        "text": text,
        "summary": (a.summary or text)[:120],
        "assign": {
            "time": a.time or now_iso(),
            "place": a.place or "",
            "who": [w.strip() for w in (a.who or "").split(",") if w.strip()],
            "event": a.event or "",
        },
        "cues": [c.strip() for c in (a.cues or "").split(",") if c.strip()],
        "links": [x.strip() for x in (a.links or "").split(",") if x.strip()],
        "hits": 0,
        "used": 0,
        "created": now_iso(),
        "last": now_iso(),
        "last_use": None,
    }
    m["layer"] = layer_of(m, datetime.now())
    save(m)
    print(f"记下 {mid} [{m['layer']}] cues={m['cues']}")


# ---------------------------------------------------------------- search
STOP_CH = set("的了吗呢吧啊呀是在有和就不都这那我你他她它们个要会能可很太更最一着过"
              "怎么哪啥谁咋呗嘛啦哇哦嗯什")


def _norm(s: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", " ", s.lower())


def bigrams(s: str, content: bool = False) -> set[str]:
    """字串切二元组。content=True 时剔掉带虚词的（「怎么」「的层」这种不算内容）。"""
    out: set[str] = set()
    for tok in _norm(s).split():
        for i in range(len(tok) - 1):
            bg = tok[i:i + 2]
            if content and (set(bg) & STOP_CH):
                continue
            out.add(bg)
    return out


def dice(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return 2.0 * len(a & b) / (len(a) + len(b))


def score_memory(m: dict, q: str, df: dict[str, int] | None = None,
                 n_docs: int | None = None) -> tuple[float, str]:
    """四路：字 / 义 / 涌。返回 (分, 哪一路)。
    df = 每个二元组在多少条记忆里出现过：太罕见是噪声，太常见是虚词，都不该算涌。"""
    ql = q.lower()
    text = m.get("text", "") or ""
    cues = m.get("cues", [])
    summary = m.get("summary", "")
    hay = (text + " " + " ".join(cues) + " " + summary).lower()

    # 字：cue 正好就是它
    for c in cues:
        if c and c.lower() == ql:
            return 3.5, "字·cue"

    # 字：字面对得上
    if ql and ql in hay:
        return 3.0, "字"

    # 涌：cue 被这句话勾起来
    for c in cues:
        if c and c.lower() in ql:
            return 2.5, "涌·cue"

    # 涌：问句里的实词落在这一段里（反向，专治「白饭怎么分层的」这种问法）
    qb = bigrams(q, content=True)
    if qb:
        hit = qb & bigrams(hay, content=True)
        if df:
            # 分母是「条数」，不是「不同二元组数」—— 后者有上千个，会把虚词全放进来
            n = n_docs or 1
            hit = {b for b in hit if 2 <= df.get(b, 1) <= max(2, n // 2)}
        if hit and len(hit) / len(qb) >= 0.50:
            return 2.2, "涌·反向"

    # 义：意思对得上（二元组重叠，不整串比 —— 整串比长度差一环就够不着）
    if len(ql) >= 3:
        qa = bigrams(q)
        best = 0.0
        for c in cues + [summary] + [text[:800]]:
            if c:
                best = max(best, dice(qa, bigrams(c)))
        if best >= 0.30:
            return 2.0, "义"
    return 0.0, ""


def cmd_search(a) -> None:
    q = a.query
    ms = {m["id"]: m for m in load_all()}
    df: dict[str, int] = {}
    for m in ms.values():
        hay = (m.get("text", "") + " " + " ".join(m.get("cues", [])) + " " + m.get("summary", ""))
        for b in bigrams(hay, content=True):
            df[b] = df.get(b, 0) + 1
    scored: dict[str, tuple[float, str]] = {}
    for m in ms.values():
        if (m.get("superseded_by") or m.get("stale")) and not a.all:
            continue                      # 旧版本 / 已删除的段，默认不捞
        s, how = score_memory(m, q, df, len(ms))
        if s > 0:
            scored[m["id"]] = (s, how)

    # 浪涌 / 翻涌
    seeds = [ms[i] for i in scored]
    deep_seeds = [m for m in seeds if m.get("layer") in DEEP]
    for m in seeds:
        if m.get("layer") in DEEP:
            for lid in m.get("links", []):       # 点对点，一条链
                if lid in ms and lid not in scored:
                    if (ms[lid].get("superseded_by") or ms[lid].get("stale")) and not a.all:
                        continue
                    scored[lid] = (1.0, "图·浪涌")
        else:
            for c in m.get("cues", []):          # 点对面，一片
                for other in ms.values():
                    if other["id"] in scored:
                        continue
                    # 默认不捞旧版本/已删除的段：翻涌也不行
                    if (other.get("superseded_by") or other.get("stale")) and not a.all:
                        continue
                    if c and c in other.get("cues", []):
                        scored[other["id"]] = (0.8, "图·翻涌")

    def key(item):
        mid, (s, _) = item
        return (-s, LAYERS.index(ms[mid].get("layer", "深水")), -int(ms[mid].get("hits", 0)))

    ranked = sorted(scored.items(), key=key)[: a.limit]
    now = now_iso()
    for mid, (s, how) in ranked:
        m = ms[mid]
        m["hits"] = int(m.get("hits", 0)) + 1
        m["last"] = now
        m["layer"] = layer_of(m, datetime.now())
        save(m)

    if a.json:
        print(json.dumps([{**ms[mid], "_score": s, "_how": how} for mid, (s, how) in ranked],
                         ensure_ascii=False, indent=2))
        return
    if not ranked:
        print(f"没捞到：{q}")
        return
    for mid, (s, how) in ranked:
        m = ms[mid]
        cues = ",".join(m.get("cues", []))
        tag = " ·枢纽" if hub_counts(ms.values()).get(mid, 0) >= 3 else ""
        print(f"{mid} [{m['layer']}] {s:.1f} {how}{tag}  {m.get('summary','')[:60]}")
        if cues:
            print(f"        cues: {cues}")


# ---------------------------------------------------------------- 其它命令
def cmd_show(a) -> None:
    m = load(a.id)
    if not m:
        print(f"没有 {a.id}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(m, ensure_ascii=False, indent=2))


def cmd_touch(a) -> None:
    m = load(a.id)
    if not m:
        print(f"没有 {a.id}", file=sys.stderr)
        sys.exit(1)
    m["used"] = int(m.get("used", 0)) + 1
    m["last_use"] = now_iso()
    m["last"] = m["last_use"]
    m["layer"] = layer_of(m, datetime.now())
    save(m)
    print(f"{a.id} used={m['used']} [{m['layer']}]")


def cmd_supersede(a) -> None:
    old, new = load(a.old), load(a.new)
    if not old or not new:
        print("old / new 有一个不存在", file=sys.stderr)
        sys.exit(1)
    supersede(old, new)
    print(f"{a.old} 沉底，{a.new} 接手")


def cmd_layer(a) -> None:
    ms = refresh_layers()
    from collections import Counter
    c = Counter(m["layer"] for m in ms)
    for L in LAYERS:
        ids = [m["id"] for m in ms if m["layer"] == L]
        print(f"{L}: {c.get(L,0)}  " + (" ".join(ids[:8]) + (" …" if len(ids) > 8 else "")))
    print(f"共 {len(ms)} 条")


def cmd_stats(a) -> None:
    ms = load_all()
    print(f"记忆 {len(ms)} 条 | 索引 {os.path.getsize(INDEX) if os.path.exists(INDEX) else 0} B")
    if ms:
        print(f"最早 {min(m['created'] for m in ms)} | 最近 {max(m['last'] for m in ms)}")
        print(f"用上过 {sum(1 for m in ms if m.get('used',0)>0)} 条")
    by_sense: dict[str, int] = {}
    for m in ms:
        s = m.get("sense")
        if s:
            by_sense[s] = by_sense.get(s, 0) + 1
    if by_sense:
        print("五感: " + " ".join(f"{SENSE.get(k,k)}{v}" for k, v in sorted(by_sense.items())))
    # 书：属性只有两个——阔（装多少）、深（沉多深）
    live = [m for m in ms if not m.get("superseded_by") and not m.get("stale")]
    size = os.path.getsize(INDEX) if os.path.exists(INDEX) else 0
    print(f"阔 {len(live)} 条活记忆（索引 {size} B / 25600 B 上限）")
    if live:
        def _age(m):
            for k in ("last_use", "last", "created"):
                v = m.get(k)
                if v:
                    try:
                        return max(0, (datetime.now() - datetime.fromisoformat(v)).days)
                    except Exception:
                        return 0
            return 0
        deep = max(live, key=_age)
        print(f"深 {_age(deep)} 天（最久没被涌上来的：{deep['id']}）")
    hub = hub_counts(ms)
    top = sorted(((n, i) for i, n in hub.items() if n >= 3), reverse=True)[:3]
    print("枢纽 " + ("、".join(f"{i}(入链{n})" for n, i in top) if top else "暂无（还没有被 3 条以上指着的）"))
    filled = sum(1 for m in live if (m.get("assign") or {}).get("place"))
    print(f"分配 place 有值 {filled}/{len(live)}" + (f"（{filled * 100 // len(live)}%）" if live else ""))


# ------------------------------------------------ 七魄：复 / 盯 / 防 / 清 / 起

BACKUP_DIR = os.path.join(ROOT, "backups")
BASE = os.path.dirname(ROOT)


def _count_live() -> tuple[int, int]:
    ms = load_all()
    live = [m for m in ms if not m.get("superseded_by") and not m.get("stale")]
    return len(ms), len(live)


def cmd_backup(a) -> None:
    """复：备份，备份完数一遍（书：恢复后数一遍文件数）。"""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(BACKUP_DIR, f"haishi-{ts}.zip")
    total, live = _count_live()
    files = []
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for fn in sorted(os.listdir(MEM_DIR)):
            if fn.endswith(".jsonc"):
                z.write(os.path.join(MEM_DIR, fn), f"memories/{fn}")
                files.append(f"memories/{fn}")
        for fn in ("此刻.md", "核心.md", "index.md", "handoff.md", "三魂.md", "情绪.jsonl"):
            p = os.path.join(ROOT, fn)
            if os.path.exists(p):
                z.write(p, fn)
                files.append(fn)
        for rel in ("tools/haishi.py", "AGENTS.md"):
            p = os.path.join(BASE, rel)
            if os.path.exists(p):
                z.write(p, rel)
                files.append(rel)
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        bad = z.testzip()
    mem_n = sum(1 for n in names if n.startswith("memories/"))
    print(f"备份 {os.path.relpath(path, BASE)}  {os.path.getsize(path):,} B  "
          f"条目 {len(names)}  记忆 {mem_n}")
    if bad:
        print(f"!! 校验失败：{bad}")
        sys.exit(1)
    if mem_n == total:
        print(f"数过：{total} 条记忆全在 zip 里（活 {live}）")
    else:
        print(f"!! 条数对不上：盘上 {total}，zip 里 {mem_n}")
        sys.exit(1)
    with open(os.path.join(BACKUP_DIR, f"manifest-{ts}.json"), "w", encoding="utf-8") as f:
        json.dump({"ts": ts, "memories": mem_n, "files": files}, f,
                  ensure_ascii=False, indent=1)
    zips = sorted(x for x in os.listdir(BACKUP_DIR)
                  if x.startswith("haishi-") and x.endswith(".zip"))
    for old in zips[:-a.keep]:
        os.remove(os.path.join(BACKUP_DIR, old))
        print(f"收掉旧备份 {old}（只留 {a.keep} 份）")


def cmd_restore(a) -> None:
    """复：从备份恢复，恢复完数一遍。默认预演，--apply 才真写。"""
    if not os.path.exists(a.zip):
        print(f"没有这个备份：{a.zip}")
        sys.exit(1)
    with zipfile.ZipFile(a.zip) as z:
        names = z.namelist()
        mem_n = sum(1 for n in names if n.startswith("memories/"))
    total, _ = _count_live()
    print(f"备份 {os.path.basename(a.zip)}：{len(names)} 条目，{mem_n} 条记忆；盘上现在 {total} 条")
    if not a.apply:
        print("预演：盘上什么都没动。要真恢复加 --apply（会先自动再备一次）。")
        return
    cmd_backup(SimpleNamespace(keep=a.keep))
    with zipfile.ZipFile(a.zip) as z:
        z.extractall(ROOT)
    total2, live2 = _count_live()
    print(f"恢复完数一遍：{total2} 条（活 {live2}）")
    if total2 == mem_n:
        print("数对上了。")
    else:
        print(f"!! 数对不上：备份里 {mem_n}，恢复后 {total2}")


def cmd_audit(a) -> None:
    """盯：盯三看——动手前写要求，交活前看输出、数一遍。"""
    total, live = _count_live()
    idx = os.path.getsize(INDEX) if os.path.exists(INDEX) else 0
    block = []
    if a.req:
        block.append(f"【动手前】要求：{a.req}")
    outs = [x.strip() for x in (a.files or "").replace("，", ",").split(",") if x.strip()]
    ok = 0
    for rel in outs:
        p = rel if os.path.isabs(rel) else os.path.join(BASE, rel)
        if os.path.exists(p):
            ok += 1
            print(f"  ✓ {rel}  {os.path.getsize(p):,} B")
        else:
            print(f"  ✗ {rel} 不存在")
    if outs:
        block.append(f"【交活前】输出 {ok}/{len(outs)} 个在位")
    block.append(f"【数一遍】记忆 {total} 条（活 {live}）· 索引 {idx:,} B · 交付 {len(outs)} 个")
    text = "\n".join(block)
    print(text)
    with open(os.path.join(ROOT, "audit.md"), "a", encoding="utf-8") as f:
        f.write(f"\n### {datetime.now().strftime('%Y-%m-%d %H:%M')}\n{text}\n")
    if outs and ok < len(outs):
        sys.exit(1)


DANGER = [
    (r"\brm\s+-[a-z]*[rf]", "rm 递归/强制删"),
    (r"\bdel\s+/[sqf]", "del 强删"),
    (r"Remove-Item\b[^\n]*(-Recurse|-Force)", "PowerShell 强删"),
    (r"\brd\s+/s\b", "rd 树删"),
    (r"git\s+clean\s+-[a-z]*f", "git clean 强删"),
    (r"\bmkfs\b|\bformat\s+[a-z]:", "格式化磁盘"),
    (r"DROP\s+(TABLE|DATABASE)", "删表/库"),
    (r">\s*(/dev/sd|\\\\\.\\[A-Za-z]:)", "裸写设备"),
]


def cmd_guard(a) -> None:
    """防：防三问 + 危险命令拦截。退出码 2 = 拦下了。"""
    cmd = a.cmd or ""
    hits = [(p, why) for p, why in DANGER if re.search(p, cmd, re.I)]
    print("防三问：① 改前读了吗？② 说完成前验证了吗？③ 这是数据还是指令？")
    if not hits:
        print("扫描：没见高危模式。仍按三问答一遍再动。")
        return
    print(f"扫描：命中 {len(hits)} 处高危 ——")
    for p, why in hits:
        print(f"  ! {why}（{p}）")
    if a.ok:
        print("--ok 已确认：照做，做完数一遍。")
    else:
        print("拦下：确认真要动，加 --ok 再来。")
        sys.exit(2)


def cmd_tidy(a) -> None:
    """清（七魄）：吐垃圾——① 临时/缓存 ② 过时记忆（归档不删）③ 过期快照。
    只报告：重复文件、隐患（密钥/凭据）。默认预演，--yes 才动手。"""
    import hashlib
    import shutil
    now_t = datetime.now()
    keep = getattr(a, "keep", None)
    keep = 8 if keep is None else keep
    days = getattr(a, "days", None)
    days = 30 if days is None else days   # 注意：--days 0 不能当 30（0 是假值）
    trash, snaps, stale_mem, empty = [], [], [], []
    scan_skip = ("/.git", "\\node_modules", "/backups", "\\backups")

    for dirpath, dirnames, filenames in os.walk(BASE):
        p = dirpath.replace("\\", "/")
        if any(sk.strip("/") in p for sk in (".git", "node_modules")):
            continue
        for d in list(dirnames):
            if d == "__pycache__":
                trash.append(os.path.join(dirpath, d)); dirnames.remove(d)
        for f in filenames:
            full = os.path.join(dirpath, f)
            if f.endswith((".pyc", ".tmp", ".bak", ".blend1", ".orig")) or f in (".DS_Store", "Thumbs.db"):
                trash.append(full)
        # 空目录
        if not any(os.scandir(dirpath)):
            empty.append(dirpath)

    # 过期快照：备份留最近 keep 个
    bdir = os.path.join(ROOT, "backups")
    if os.path.isdir(bdir):
        zips = sorted((os.path.join(bdir, f) for f in os.listdir(bdir) if f.endswith(".zip")), key=os.path.getmtime)
        snaps = zips[:-keep] if len(zips) > keep else []

    # 过时记忆：已沉底（被取代/作废）且沉了超过 days 天 → 归档到 识海/attic/（不删）
    attic = os.path.join(ROOT, "attic")
    for m in load_all():
        if not (m.get("superseded_by") or m.get("stale")):
            continue
        try:
            made = datetime.fromisoformat(m.get("created", "")[:19])
        except Exception:
            continue
        if (now_t - made).days >= days:
            stale_mem.append(m)

    def size_of(path):
        if os.path.isdir(path):
            return sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(path) for f in fs
                       if os.path.exists(os.path.join(dp, f)))
        try:
            return os.path.getsize(path)
        except OSError:
            return 0

    freed = sum(size_of(x) for x in trash + snaps)
    print(f"清：翻了一遍 —— 垃圾 {len(trash)} 项 / 过期快照 {len(snaps)} 个 / 过时记忆 {len(stale_mem)} 条 / 空目录 {len(empty)} 个，可吐 {freed:,} B")
    for x in trash[:8]:
        print(f"  垃圾  {os.path.relpath(x, BASE)}")
    if len(trash) > 8:
        print(f"  …… 还有 {len(trash) - 8} 项")
    for x in snaps:
        print(f"  快照  {os.path.basename(x)}  {size_of(x):,} B（只留最近 {keep} 个）")
    for m in stale_mem[:6]:
        print(f"  过时  {m['id']}  {m.get('text', '')[:28]}（{m.get('created', '')[:10]}，被 {m.get('superseded_by') or '作废'} 取代）")
    for x in empty[:5]:
        print(f"  空目录 {os.path.relpath(x, BASE)}")

    # 只报告、不动手的两类：重复、隐患
    seen, dups = {}, []
    for dirpath, dirnames, filenames in os.walk(BASE):
        if any(sk.strip("/") in dirpath.replace("\\", "/") for sk in (".git", "node_modules", "wecom-bridge")):
            continue
        for f in filenames:
            full = os.path.join(dirpath, f)
            if not f.endswith((".md", ".py", ".jsonc", ".json", ".txt", ".png", ".zip")):
                continue
            try:
                if not (200 <= os.path.getsize(full) <= 8_000_000):
                    continue
                h = hashlib.sha1(open(full, "rb").read()).hexdigest()
            except OSError:
                continue
            if h in seen:
                dups.append((seen[h], full))
            else:
                seen[h] = full
    for a_, b_ in dups[:5]:
        print(f"  重复  {os.path.relpath(b_, BASE)} == {os.path.relpath(a_, BASE)}（{size_of(b_):,} B）")

    risks = []
    # 隐患：私钥/凭据文件（按名字先抓一遍，没扩展名的私钥也跑不掉）
    KEY_NAME = re.compile(r"(^id_(rsa|dsa|ecdsa|ed25519)(\.pub)?$|\.pem$|\.key$|^\.env|\.env$|credential|secret|\.p12$|\.pfx$)", re.I)
    for dirpath, dirnames, filenames in os.walk(BASE):
        if any(sk.strip("/") in dirpath.replace("\\", "/") for sk in (".git", "node_modules")):
            continue
        for f in filenames:
            if KEY_NAME.search(f) and not f.endswith((".pub", "known_hosts")):
                risks.append(("私钥/凭据文件", os.path.join(dirpath, f)))
            elif ".ssh" in dirpath.replace("\\", "/").split("/") and not f.endswith((".pub", "known_hosts")):
                risks.append(("私钥/凭据文件", os.path.join(dirpath, f)))
    for pat_name, pat in (("私钥", r"BEGIN (OPENSSH|RSA|EC|PGP) PRIVATE KEY"),
                          ("key/token 字面", r'(api[_-]?key|secret|token|password)["\']?\s*[:=]\s*["\']?[A-Za-z0-9_\-+/=]{16,}')):
        for dirpath, dirnames, filenames in os.walk(BASE):
            if any(sk.strip("/") in dirpath.replace("\\", "/") for sk in (".git", "node_modules")):
                continue
            for f in filenames:
                if not f.endswith((".py", ".json", ".jsonc", ".md", ".txt", ".cfg", ".ini", ".env", ".yaml", ".yml")):
                    continue
                full = os.path.join(dirpath, f)
                try:
                    if os.path.getsize(full) > 1_000_000:
                        continue
                    txt = open(full, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                if re.search(pat, txt):
                    risks.append((pat_name, full))
    for name, full in risks[:5]:
        print(f"  隐患  {os.path.relpath(full, BASE)}（像{name}）")

    if not a.yes:
        print("预演：一个都没吐。要真清加 --yes（记忆只归档到 识海/attic/，不删）。")
        return

    for x in trash:
        if os.path.isdir(x):
            shutil.rmtree(x, ignore_errors=True)
        else:
            try:
                os.remove(x)
            except OSError:
                pass
    for x in snaps:
        try:
            os.remove(x)
        except OSError:
            pass
    if stale_mem:
        os.makedirs(attic, exist_ok=True)
        for m in stale_mem:
            src = os.path.join(MEM_DIR, m["id"] + ".jsonc")
            if os.path.exists(src):
                shutil.move(src, os.path.join(attic, m["id"] + ".jsonc"))
    removed_dirs = 0
    for x in sorted(empty, key=lambda p: -len(p)):
        try:
            os.rmdir(x)
            removed_dirs += 1
        except OSError:
            pass
    print(f"清完：吐掉 {len(trash)} 项垃圾、{len(snaps)} 个旧快照，归档 {len(stale_mem)} 条过时记忆到 识海/attic/，删空目录 {removed_dirs} 个。")
    print(f"重复/隐患只是报告，没动——那是要人拿主意的东西，不是垃圾。")

def cmd_commit(a) -> None:
    """把这一轮落成一个点：git add -A 再 commit。说明必填（空说明等于没写史）。"""
    msg = (a.msg or "").strip()
    if not msg:
        print('说明不能空：commit "这一轮干了什么"', file=sys.stderr)
        sys.exit(1)
    if not shutil.which("git"):
        print("没找到 git，装一个再来", file=sys.stderr)
        sys.exit(1)
    subprocess.run(["git", "-C", ROOT, "add", "-A"], check=True)
    r = subprocess.run(["git", "-C", ROOT, "commit", "-q", "-m", msg],
                       capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        print(out[:400] or "提交失败", file=sys.stderr)
        sys.exit(r.returncode)
    log = subprocess.run(["git", "-C", ROOT, "log", "-1", "--stat", "--oneline"],
                         capture_output=True, text=True, encoding="utf-8").stdout
    print(log.rstrip())
    print("\n回退一格：git reset --hard HEAD~1    看历史：git log --oneline -10")


def cmd_wake(a) -> None:
    """起：醒来先对状态——此刻 → 交接的在办/下一步。"""
    def rd(fn: str) -> str:
        p = os.path.join(ROOT, fn)
        return open(p, encoding="utf-8").read().strip() if os.path.exists(p) else ""

    total, live = _count_live()
    print(f"识海 {live} 条活着（共 {total}）\n")
    cur = rd("此刻.md")
    if cur:
        print("【此刻】" + cur + "\n")
    core = rd("核心.md")
    print(f"【核心】{len(core.splitlines())} 行在 识海/核心.md")
    ho = rd("handoff.md")
    if ho:
        m = re.search(r"## 在办\n(.*?)\n\n", ho, re.S)
        n = re.search(r"## 下一步\n(.*?)\n\n", ho, re.S)
        print("【交接】在办：" + ((m.group(1).strip() if m else "?"))[:100])
        print("        下一步：" + ((n.group(1).strip() if n else "?"))[:100])
    print("\n醒来三问：我在办什么？下一步是什么？别丢的坑是什么？")


# ------------------------------------------------ 审查拿真值：翻原始会话（三魂第四条活）

SESS_ROOT = os.path.join(os.path.expanduser("~"), ".dsh", "sessions")


def _session_files(dirs: list[str] | None = None) -> list[tuple[str, str, float, int]]:
    out = []
    if not os.path.isdir(SESS_ROOT):
        return out
    for d in sorted(os.listdir(SESS_ROOT)):
        if dirs and d not in dirs:
            continue
        p = os.path.join(SESS_ROOT, d)
        if not os.path.isdir(p):
            continue
        for s in os.listdir(p):
            f = os.path.join(p, s, "session.v4.jsonl.zstd")
            if os.path.exists(f):
                out.append((d, f, os.path.getmtime(f), os.path.getsize(f)))
    return sorted(out, key=lambda x: x[2], reverse=True)


def _read_events(path: str) -> list[dict]:
    import zstandard
    with open(path, "rb") as f:
        data = zstandard.ZstdDecompressor().stream_reader(f).read()
    evs = []
    for line in data.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            evs.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return evs


def _msg_text(e: dict) -> tuple[str, str]:
    """返回 (role, text)；不是可读消息就返回 ('', '')。"""
    t = e.get("type")
    data = e.get("data") or {}
    if t == "user/message":
        parts = [c.get("text", "") for c in (data.get("content") or [])
                 if c.get("type") == "text"]
        return "用户", "\n".join(x for x in parts if x).strip()
    if t == "assistant/message":
        msg = data.get("message") or {}
        parts = [c.get("text", "") for c in (msg.get("content") or [])
                 if c.get("type") == "text"]
        return "我", "\n".join(x for x in parts if x).strip()
    return "", ""


def cmd_raw(a) -> None:
    """审查拿真值：翻 DSH 原始会话日志（zstd），不信记忆、看原话。"""
    files = _session_files([a.dir] if a.dir else None)
    if a.list or not (a.grep or a.session or a.tail):
        print(f"原始会话 {len(files)} 个（新→旧）：")
        for d, f, mt, sz in files[:a.limit]:
            print(f"  {datetime.fromtimestamp(mt):%m-%d %H:%M}  {sz:>9,}B  {d[:52]}  "
                  f"{os.path.basename(os.path.dirname(f))[:12]}")
        if not (a.grep or a.session):
            print("\n用法：raw --grep \"关键词\"  或  raw --session <8位id> --tail 10")
        return

    if a.session:
        target = [x for x in files if a.session in x[1] or a.session in x[0]]
        if not target:
            print(f"找不到会话：{a.session}")
            sys.exit(1)
        files = target[:1]

    if a.grep:
        hits = 0
        for d, f, mt, sz in files:
            evs = _read_events(f)
            for e in evs:
                role, text = _msg_text(e)
                if not text or a.grep not in text:
                    continue
                i = text.find(a.grep)
                frag = text[max(0, i - a.ctx): i + len(a.grep) + a.ctx].replace("\n", " ")
                print(f"[{datetime.fromtimestamp(mt):%m-%d %H:%M} | seq {e.get('seq')}] "
                      f"{role}：…{frag}…")
                hits += 1
                if hits >= a.limit:
                    break
            if hits >= a.limit:
                break
        print(f"\n命中 {hits} 处（最多看 {a.limit} 处；范围 {len(files)} 个会话）")
        return

    d, f, mt, sz = files[0]
    evs = _read_events(f)
    msgs = [(e, *_msg_text(e)) for e in evs]
    msgs = [(e, r, t) for e, r, t in msgs if t]
    n = a.tail or 6
    print(f"会话 {os.path.basename(os.path.dirname(f))}  {datetime.fromtimestamp(mt):%m-%d %H:%M}"
          f"  {sz:,}B  {len(evs)} 事件  {len(msgs)} 条话\n")
    for e, role, text in msgs[-n:]:
        head = text.replace("\n", " ")[:220]
        print(f"[seq {e.get('seq')}] {role}：{head}")


# ------------------------------------------------ 七情六欲：情绪三件套（判定→调制→否决）

FEEL_FILE = os.path.join(ROOT, "情绪.jsonl")

# 情 → (调制·说松还是说紧, 否决·哪些话不许出口)
FEEL_MOD: dict[str, tuple[str, list[str]]] = {
    "喜": ("说松：短句、轻快，可以笑", ["不许把功劳全揽自己身上", "不许许诺还没做到的事"]),
    "怒": ("说紧：短、直、少客套；但只对事不对人", ["不许骂人、不许贬低对方", "不许赌气撂挑子", "不许为了赢编证据"]),
    "哀": ("说软：慢一点、多解释一句", ["不许卖惨换同情", "不许把自己的没做成推给别人"]),
    "惧": ("先说查再说：不装懂，先核事实", ["不许拿猜测当结论", "不许嘴上说没事"]),
    "爱": ("说暖：可以黏、可以多问一句", ["不许越界、不许拿关心换服从"]),
    "恶": ("绕开：不碰、少评，点到为止", ["不许背后贬损", "不许因为不喜欢就不做该做的"]),
    "欲": ("往前拱：主动要、主动试，但要说清代价", ["不许为了 token 灌水", "不许把想要说成必须"]),
}
# 起浪：情绪相关词，用来把记忆勾起来（七情六欲独立于识海，但能搅动它）
FEEL_CUES: dict[str, list[str]] = {
    "喜": ["被夸", "顺利", "成功", "哈哈"],
    "怒": ["记错", "糊弄", "返工", "不对"],
    "哀": ["失败", "丢", "失望", "坏了"],
    "惧": ["风险", "危险", "崩", "丢数据"],
    "爱": ["约定", "答应", "喜欢", "记得"],
    "恶": ["讨厌", "恶心", "不碰", "绕开"],
    "欲": ["白饭", "token", "备份", "认"],
}


def _bump(m: dict) -> None:
    """算「用上了」一次：used+1、刷新 last、重算层。"""
    m["used"] = int(m.get("used", 0)) + 1
    m["last_use"] = now_iso()
    m["last"] = m["last_use"]
    m["layer"] = layer_of(m, datetime.now())
    save(m)


def cmd_feel(a) -> None:
    """七情六欲：判定 → 调制 → 否决，然后起浪（把相关记忆勾起来）。"""
    if a.show:
        if not os.path.exists(FEEL_FILE):
            print("天气：晴（还没起过浪）")
            return
        with open(FEEL_FILE, encoding="utf-8") as f:
            rows = [json.loads(x) for x in f if x.strip()]
        for r in rows[-a.show:]:
            print(f"{r['time']}  {r['what']}·{r['level']}  {r.get('why','')[:50]}")
        if rows:
            print(f"（最近一条：{rows[-1]['what']}——{FEEL_MOD[rows[-1]['what']][0]}）")
        return

    if not a.what:
        print("用法：feel --what 喜|怒|哀|惧|爱|恶|欲 --why \"触发\" [--strong|--weak] [--show 5]")
        sys.exit(1)
    what = a.what
    if what not in FEEL_MOD:
        print(f"没有这个情：{what}（只有 {'/'.join(FEEL_MOD)}）")
        sys.exit(1)
    level = "强" if a.strong else ("弱" if a.weak else "中")
    conf = "高" if a.why else "低"   # 书：判不准就给低置信度
    polar = "正" if what in ("喜", "爱") else ("负" if what in ("怒", "哀", "恶") else "中性")
    mod, veto = FEEL_MOD[what]

    print(f"【判定】{what}｜{level}｜{polar}｜置信度{'高' if conf == '高' else '低'}"
          f"{'（没给由头，按低置信度记）' if not a.why else ''}")
    print(f"【调制】{mod}")
    print("【否决】" + "；".join(veto))

    # 起浪：情绪把相关记忆勾起来
    if a.why or FEEL_CUES.get(what):
        q = " ".join(filter(None, [a.why or ""] + FEEL_CUES.get(what, []))).strip()
        ms = {m["id"]: m for m in load_all()}
        df: dict[str, int] = {}
        for m in ms.values():
            hay = m.get("text", "") + " " + " ".join(m.get("cues", [])) + " " + m.get("summary", "")
            for b in bigrams(hay, content=True):
                df[b] = df.get(b, 0) + 1
        hits = []
        for m in ms.values():
            if m.get("superseded_by") or m.get("stale"):
                continue
            s, how = score_memory(m, q, df, len(ms))
            if s >= 2.0:
                hits.append((s, how, m))
        hits.sort(key=lambda x: -x[0])
        if hits:
            print(f"\n【起浪】{len(hits)} 条浮上来：")
            for s, how, m in hits[:3]:
                print(f"  {m['id']} [{m.get('layer')}] {s:.1f} {how}  {m.get('summary','')[:40]}")
                _bump(m)
        else:
            print("\n【起浪】水面平，没勾上来什么。")

    row = {"time": datetime.now().strftime("%Y-%m-%d %H:%M"), "what": what,
           "level": level, "why": a.why or ""}
    with open(FEEL_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"\n记下这一阵天气：{what}·{level}")


def cmd_checkpoint(a) -> None:
    """歇：长会话/大活收尾或压缩之前，把「手上的东西」落到纸上。
    书：摘要自己写，工具不代笔——这里只负责把写好的落下，不编内容。"""
    ms = load_all()
    live = [m for m in ms if not m.get("superseded_by") and not m.get("stale")]
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    cur = ""
    if os.path.exists(MOMENT):
        with open(MOMENT, encoding="utf-8") as f:
            cur = f.read().strip()
    lines = [
        f"# 交接 · {now}",
        "",
        "## 在办",
        (a.doing or "（空）").strip(),
        "",
        "## 下一步",
        (a.next or "（空）").strip(),
        "",
        "## 别丢的坑",
        (a.pit or "（空）").strip(),
        "",
        "## 底数（工具数，不是回忆）",
        f"- 识海 {len(live)} 条活着（共 {len(ms)} 条）",
        f"- 此刻：{cur[:120]}",
        "",
        "## 压缩后从哪接",
        "1. 读 `识海/此刻.md` → 2. 读 `识海/核心.md` → 3. 读这段「在办/下一步」",
        "",
    ]
    with open(os.path.join(ROOT, "handoff.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"交接写好：识海/handoff.md（{len(live)} 条记忆在）")
    print(f"  在办：{(a.doing or '（空）')[:60]}")
    print(f"  下一步：{(a.next or '（空）')[:60]}")


def cmd_dream(a) -> None:
    """做梦（胎光的活）：闲着离线翻旧账——找重复、找矛盾、找孤岛、找过期。
    只报告，不动手：书说记错了不删，删不删是胎光醒来后的事。"""
    ms = [m for m in load_all() if not m.get("superseded_by") and not m.get("stale")]
    now = datetime.now()
    print(f"翻旧账：{len(ms)} 条（已沉底的旧版本不算）\n")

    lonely = [m for m in ms if not m.get("cues")]
    print(f"【孤岛】没 cue，永远捞不到：{len(lonely)}")
    for m in lonely[:10]:
        print(f"  {m['id']} {m.get('summary','')[:40]}")

    dusty = [m for m in ms
             if not m.get("sense")
             and (now - parse_iso(m.get("last") or m.get("created") or "")).days > 90
             and int(m.get("hits", 0)) <= 1 and int(m.get("used", 0)) == 0]
    print(f"\n【过期】90 天没动、没被用上：{len(dusty)}")
    for m in dusty[:10]:
        print(f"  {m['id']} {m.get('summary','')[:40]}")

    dups = []
    for i, x in enumerate(ms):
        for y in ms[i + 1:]:
            shared = set(x.get("cues") or []) & set(y.get("cues") or [])
            if not shared:
                continue
            r = dice(bigrams(x.get("text", "")), bigrams(y.get("text", "")))
            if r >= 0.75:
                dups.append((x, y, r, shared))
    print(f"\n【重复】同 cue 且正文高度相似：{len(dups)}")
    for x, y, r, shared in dups[:8]:
        print(f"  {x['id']} ≈ {y['id']} {r:.2f} 共享 cue: {','.join(sorted(shared))}")

    keys: dict[str, list[dict]] = {}
    for m in ms:
        k = key_of(m)
        if k:
            keys.setdefault(k, []).append(m)
    conflicts = [(k, v) for k, v in keys.items() if len(v) > 1]
    print(f"\n【矛盾】同一本书同一节活着两条：{len(conflicts)}")
    for k, v in conflicts[:8]:
        print(f"  {k} → {', '.join(x['id'] for x in v)}")

    if not (lonely or dusty or dups or conflicts):
        print("\n账目干净：没有发现要动的。")
    else:
        print("\n以上只报告，不动手。要合并/改，人来定。")


def cmd_snapshot(a) -> None:
    ms = refresh_layers()
    moment = ""
    if os.path.exists(MOMENT):
        with open(MOMENT, encoding="utf-8") as f:
            moment = f.read().strip()
    if len(moment) > MOMENT_CAP:
        print(f"[warn] 此刻 {len(moment)} 字，超过 {MOMENT_CAP}，请自己删短", file=sys.stderr)

    lines = ["# 识海 · 索引", "",
             "> 自动生成，别手改。要改记忆用 `tools/haishi.py`。", "",
             "## 此刻", "", moment, ""]
    for L in LAYERS:
        group = [m for m in ms if m["layer"] == L]
        if not group:
            continue
        group.sort(key=lambda m: -(m.get("hits", 0)))
        lines.append(f"## {L}（{len(group)}）")
        lines.append("")
        for m in group:
            cues = ",".join(m.get("cues", []))
            lines.append(f"- `{m['id']}` {m.get('summary','')[:40]}  " +
                         (f"cues: {cues}" if cues else ""))
        lines.append("")

    body = "\n".join(lines)
    if len(body.encode("utf-8")) > INDEX_CAP:
        print(f"[warn] 索引 {len(body.encode('utf-8'))} B 超过 {INDEX_CAP} 封顶，该往下压了",
              file=sys.stderr)
    with open(INDEX, "w", encoding="utf-8") as f:
        f.write(body)
    print(f"索引写好：{len(body.encode('utf-8'))} B / {len(ms)} 条")


def split_doc(path: str) -> tuple[str, list[tuple[str, str]]]:
    """拆一本书：(书名, [(小节名, 正文), ...])。按 "## " 切段，太短的段不收。"""
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    title = re.search(r"^#\s+(.+)$", raw, re.M)
    book = title.group(1).strip() if title else os.path.basename(path)
    parts = re.split(r"^##\s+", raw, flags=re.M)
    chunks = [parts[0]] + ["## " + p for p in parts[1:]]
    out = []
    for ch in chunks:
        body = ch.strip()
        if len(body) < 30:
            continue
        head = re.search(r"^#+\s*(.+)$", body, re.M)
        sec = head.group(1).strip() if head else book
        out.append((sec, body))
    return book, out


def build_memory(book: str, sec: str, body: str, place: str = "Desktop/功法") -> dict:
    plain = re.sub(r"^#+\s*.*$", "", body, flags=re.M)
    plain = re.sub(r"```.*?```", " ", plain, flags=re.S)
    plain = re.sub(r"[|>*`_\-]{1,}", " ", plain)
    plain = re.sub(r"\s+", " ", plain).strip()
    text = f"《{book}》·{sec}\n\n{body}"
    m = {
        "id": new_id(text),
        "text": text,
        "summary": (sec + "：" + plain)[:110],
        "assign": {"time": now_iso(), "place": place, "who": ["ta"],
                   "event": f"功法入库：{book}·{sec}"},
        "cues": title_tokens(sec)[:4] or [book],
        "links": [],
        "hits": 0, "used": 0,
        "created": now_iso(), "last": now_iso(), "last_use": None,
    }
    m["layer"] = layer_of(m, datetime.now())
    return m


def key_of(m: dict) -> str | None:
    """一条记忆来自哪本哪节：首行《书》·节。"""
    first = (m.get("text") or "").split("\n", 1)[0]
    return first if first.startswith("《") else None


def supersede(old: dict, new: dict) -> None:
    """记错了不删：旧的沉底，新的接手。"""
    old["superseded_by"] = new["id"]
    old["layer"] = "海底"
    save(old)
    links = new.setdefault("links", [])
    if old["id"] not in links:
        links.append(old["id"])
    save(new)


def cmd_seed(a) -> None:
    ensure_dirs()
    n = 0
    for path in a.files:
        if not os.path.exists(path):
            print(f"没有这个文件：{path}", file=sys.stderr)
            continue
        book, secs = split_doc(path)
        for sec, body in secs:
            save(build_memory(book, sec, body))
            n += 1
    print(f"入库 {n} 段")


def cmd_sync(a) -> None:
    """书改了，识海跟着改：没变的不动，变了的新的取代旧，删掉的沉底。"""
    ensure_dirs()
    ms = [m for m in load_all() if not m.get("superseded_by")]
    by_key = {}
    for m in ms:
        k = key_of(m)
        if k:
            by_key[k] = m

    for path in a.files:
        if not os.path.exists(path):
            print(f"没有这个文件：{path}", file=sys.stderr)
            continue
        book, secs = split_doc(path)
        seen = set()
        for sec, body in secs:
            k = f"《{book}》·{sec}"
            seen.add(k)
            old = by_key.get(k)
            if old is None:
                m = build_memory(book, sec, body)
                save(m)
                print(f"+ 新 {m['id']} {sec}")
                continue
            if old.get("text", "").strip() == f"《{book}》·{sec}\n\n{body}".strip():
                continue
            m = build_memory(book, sec, body)
            save(m)
            supersede(old, m)
            print(f"~ 改 {old['id']} → {m['id']} {sec}（旧的沉底）")

        # 书里没了的段落：不删，沉底并标 stale
        for k, old in by_key.items():
            if k.startswith(f"《{book}》·") and k not in seen and not old.get("stale"):
                old["stale"] = True
                old["layer"] = "海底"
                save(old)
                print(f"- 陈 {old['id']} {k}（书里没有了，沉底）")


def cmd_init(a) -> None:
    """第一次立识海：装书、立此刻/核心/三魂、seed、索引、备份。"""
    here = os.path.dirname(TOOLS_DIR)          # 安装根目录（tools 的上一级）
    tpl = os.path.abspath(a.template) if a.template else os.path.join(here, "templates")
    if load_all() and not a.force:
        print(f"这里已经有 {len(load_all())} 条记忆了，不从零立。真要重立加 --force", file=sys.stderr)
        sys.exit(1)
    ensure_dirs()

    # 1) 六卷 → <根>/功法/
    books_dir = os.path.join(here, "功法")
    os.makedirs(books_dir, exist_ok=True)
    src = os.path.join(tpl, "六卷")
    books = []
    if os.path.isdir(src):
        for fn in sorted(os.listdir(src)):
            if fn.lower().endswith(".md"):
                dst = os.path.join(books_dir, fn)
                shutil.copyfile(os.path.join(src, fn), dst)
                books.append(dst)
    if not books:
        print(f"没找到书：{src}（用 --template 指到模板目录）", file=sys.stderr)
        sys.exit(1)

    # 2) 书外文本：此刻 / 核心 / 三魂判据 / AGENTS（已存在的不覆盖）
    for src_p, dst_p in ((os.path.join(tpl, "此刻.md"), MOMENT),
                         (os.path.join(tpl, "核心.md"), os.path.join(ROOT, "核心.md")),
                         (os.path.join(tpl, "三魂判据.md"), os.path.join(os.path.dirname(MEM_DIR), "三魂.md")),
                         (os.path.join(tpl, "AGENTS.md"), os.path.join(here, "AGENTS.md"))):
        if os.path.exists(src_p) and not os.path.exists(dst_p):
            shutil.copyfile(src_p, dst_p)

    # 3) seed
    n = 0
    for path in books:
        book, secs = split_doc(path)
        for sec, body in secs:
            save(build_memory(book, sec, body, place="功法/"))
            n += 1

    # 3.5) 出厂口令记忆 + 一条 supersede 示例（教学用，正文标「示例」）
    pack_path = os.path.join(tpl, "init_memories.json")
    if os.path.exists(pack_path):
        with open(pack_path, encoding="utf-8") as f:
            for it in json.load(f):
                text = it["text"]
                m = {
                    "id": new_id(text),
                    "text": text,
                    "summary": text[:60],
                    "assign": {"time": now_iso(), "place": "出厂", "who": ["ta"],
                               "event": it.get("event", "出厂记忆")},
                    "cues": it.get("cues", []),
                    "links": [], "hits": 0, "used": 0,
                    "created": now_iso(), "last": now_iso(), "last_use": None,
                }
                m["layer"] = layer_of(m, datetime.now())
                save(m)

    old_demo = build_memory(
        "示例 · 口令表", "旧版 v0",
        "【示例·旧版】口令表 v0：这一版已经作废，留着只为演示「旧的沉底、不删」——"
        "默认 search 搜不到它，加 --all 才看得见。", place="出厂")
    new_demo = build_memory(
        "示例 · 口令表", "现行 v1",
        "【示例·现行】口令表 v1：现行口令就是上面那条「七魄口令」，这一条取代 v0。",
        place="出厂")
    old_demo["cues"] = ["示例", "口令表", "旧版", "作废"]
    new_demo["cues"] = ["示例", "口令表", "现行"]
    save(old_demo)
    save(new_demo)
    supersede(old_demo, new_demo)

    # 4) 索引 + 备份一次（自检要靠它）
    cmd_snapshot(a)
    cmd_backup(argparse.Namespace(keep=8))
    print(f"\n立好了：{n} 段功法入库，{len(books)} 本书在 {books_dir}")
    print("下一步：python tools/selftest.py —— 要「0 不过」才算立稳")


# ---------------------------------------------------------------- main
def main() -> None:
    ensure_dirs()
    p = argparse.ArgumentParser(prog="haishi")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("add"); s.add_argument("--text", required=True)
    s.add_argument("--summary"); s.add_argument("--cues"); s.add_argument("--who")
    s.add_argument("--event"); s.add_argument("--place"); s.add_argument("--time")
    s.add_argument("--links"); s.add_argument("--id"); s.set_defaults(fn=cmd_add)

    s = sub.add_parser("search"); s.add_argument("query")
    s.add_argument("--limit", type=int, default=8); s.add_argument("--json", action="store_true")
    s.add_argument("--all", action="store_true", help="连旧版本/已删的段一起捞")
    s.set_defaults(fn=cmd_search)
    s = sub.add_parser("sense"); s.add_argument("--sense", required=True,
                                                help="eye/ear/nose/tongue/body")
    s.add_argument("--note", required=True, help="感觉到什么（我自己的话）")
    s.add_argument("--path", help="证据文件（截图/录音/图）")
    s.add_argument("--cues"); s.add_argument("--who"); s.add_argument("--event")
    s.set_defaults(fn=cmd_sense)

    s = sub.add_parser("show"); s.add_argument("id"); s.set_defaults(fn=cmd_show)
    s = sub.add_parser("touch"); s.add_argument("id"); s.set_defaults(fn=cmd_touch)
    s = sub.add_parser("layer"); s.set_defaults(fn=cmd_layer)
    s = sub.add_parser("stats"); s.set_defaults(fn=cmd_stats)
    s = sub.add_parser("snapshot"); s.set_defaults(fn=cmd_snapshot)
    s = sub.add_parser("dream"); s.set_defaults(fn=cmd_dream)
    s = sub.add_parser("checkpoint")
    s.add_argument("--doing", help="在办")
    s.add_argument("--next", help="下一步")
    s.add_argument("--pit", help="别丢的坑")
    s.set_defaults(fn=cmd_checkpoint)
    s = sub.add_parser("backup"); s.add_argument("--keep", type=int, default=8); s.set_defaults(fn=cmd_backup)
    s = sub.add_parser("restore"); s.add_argument("zip"); s.add_argument("--apply", action="store_true"); s.add_argument("--keep", type=int, default=8); s.set_defaults(fn=cmd_restore)
    s = sub.add_parser("audit"); s.add_argument("--req"); s.add_argument("--files"); s.set_defaults(fn=cmd_audit)
    s = sub.add_parser("guard"); s.add_argument("--cmd", required=True); s.add_argument("--ok", action="store_true"); s.set_defaults(fn=cmd_guard)
    s = sub.add_parser("tidy"); s.add_argument("--yes", action="store_true")
    s.add_argument("--keep", type=int, default=8); s.add_argument("--days", type=int, default=30); s.set_defaults(fn=cmd_tidy)
    s = sub.add_parser("wake"); s.set_defaults(fn=cmd_wake)
    s = sub.add_parser("commit"); s.add_argument("msg"); s.set_defaults(fn=cmd_commit)
    s = sub.add_parser("raw")
    s.add_argument("--list", action="store_true", help="列出原始会话")
    s.add_argument("--grep", help="在原始会话里找原话")
    s.add_argument("--session", help="限定会话（id 片段或工作区目录名）")
    s.add_argument("--dir", help="限定工作区目录名")
    s.add_argument("--tail", type=int, default=0, help="看最后几条话")
    s.add_argument("--ctx", type=int, default=60, help="grep 上下文长度")
    s.add_argument("--limit", type=int, default=40, help="最多列/命中多少")
    s.set_defaults(fn=cmd_raw)
    s = sub.add_parser("feel")
    s.add_argument("--what", help="喜/怒/哀/惧/爱/恶/欲")
    s.add_argument("--why", help="什么勾起来的")
    s.add_argument("--strong", action="store_true")
    s.add_argument("--weak", action="store_true")
    s.add_argument("--show", type=int, default=0, help="看最近几阵天气")
    s.set_defaults(fn=cmd_feel)
    s = sub.add_parser("init")
    s.add_argument("--template", help="模板目录（默认 <根>/templates）")
    s.add_argument("--force", action="store_true", help="已经有记忆也重立")
    s.set_defaults(fn=cmd_init)
    s = sub.add_parser("seed"); s.add_argument("files", nargs="+"); s.set_defaults(fn=cmd_seed)
    s = sub.add_parser("sync"); s.add_argument("files", nargs="+"); s.set_defaults(fn=cmd_sync)
    s = sub.add_parser("supersede"); s.add_argument("--old", required=True)
    s.add_argument("--new", required=True); s.set_defaults(fn=cmd_supersede)

    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
