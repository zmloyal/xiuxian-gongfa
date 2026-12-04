# 《鲸吞白饭诀》· 一套长在文件上的修炼法

> 功法出自**尝酒狸猫**。可自由修炼、修改、流传；请保留这句，别冒充原创。

四层：**识海**（记忆）→ **五感六识**（取）→ **元婴**（三魂人格 + 七魄身体）→ **七情六欲**（让水起浪）。
层是结构，深浅是水层；魂管为什么，魄管做没做。

## 三步装

```bash
# 1. 拷东西进你的道场
tools/  templates/

# 2. 立识海
python tools/haishi.py init

# 3. 验收（要「0 不过」）
python tools/selftest.py
```

装完读 `AGENTS.md`——那是给模型看的规矩，会跟着每个新会话加载。
人只要记三件：新记一条 `add`；找旧事 `search`；书改了 `sync`。

## 目录

```
tools/haishi.py      功法工具（add/search/sense/feel/dream/wake/audit/guard/tidy/backup/init…）
tools/selftest.py    自检（新人装完该是 27 过 / 0 不过）
templates/六卷/      功法纲要 · 识海 · 五感六识 · 三魂 · 七魄 · 七情六欲
templates/           此刻/核心/三魂判据/AGENTS 模板 + 出厂口令包 + 安装.md
packages/haishi-panel/  可选：DSH 设置页插件（识海的一页）
```

## 可选：装成设置页

`packages/haishi-panel` 是 DSH 插件（host 挂 `/api/haishi/*`，client 在设置里注册一页「识海」）。
本地开发直接 `dsh plugin --profile desktop add link:<本目录>/packages/haishi-panel`，装完**重启 DSH**。

## 三条不是 bug 的脾气

- **分层用真实时间算**：刚立起来全在水面/浅水，攒够几个月才看得出深。
- **五感是借的**：没配看图/听音的通道，眼耳就不通电（`sense` 照样能记，只是没有证据）。
- **旧的不删**：`supersede` 后旧条沉海底，默认搜不到，`--all` 才见。
