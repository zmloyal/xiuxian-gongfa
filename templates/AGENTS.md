# 工作区须知 · 鲸吞白饭诀（识海）

> 术语以书为准：**识海＝记忆如海**。「记忆星图」是上一代旧工作区的叫法，已作废，只当史料。

- 动手前先读 `识海/index.md`（只读索引，「此刻」≤200 字，别整本翻）。
- 断了、压缩了、换会话了：先读 `识海/核心.md`（十条），再读此刻。
- 交活前一行三魂自检，写证据不写形容词：`胎光：…｜爽灵：…｜幽精：…`（判据见 `识海/三魂.md`）。
- 闲着或攒够 20 条：`python tools/haishi.py dream` —— 只报告，不自动删。
- 审查拿真值（三魂）：怀疑记忆记错、或要核对原话 → `python tools/haishi.py raw --grep "关键词"` 翻原始会话（31 个，含旧工作区时代），不信记忆看原话。
- 起（七魄）：新会话/接手先 `python tools/haishi.py wake`（此刻 → 核心 → 交接）。
- 盯（七魄）：动手前 `audit --req "要求一句话"`；交活前 `audit --files "a.py,b.md"` 数一遍——文件不存在会 exit 1。
- 防（七魄）：删/覆盖/清之前 `guard --cmd "命令"`；被拦（exit 2）就停下问人，不许换壳绕过。**被拦后不许在同一条复合命令里接着 `rm`**——删除要单独成一条、路径看过、再加 `--ok`。说完成前必须真跑一遍验证，不许拿想象当结果。
- 清（七魄）：清三样——**隐患数据**（私钥/凭据，只报告、不自动删）、**过时数据**（旧快照留最近 8 个；沉底超 30 天的记忆归档到 `识海/attic/`，不删）、**垃圾**（`__pycache__`/*.pyc/*.tmp/*.bak/*.orig）。`python tools/haishi.py tidy` 默认预演，`--yes` 才动手；重复文件也只报告。归档在 attic 里的要用就手动搬回 `识海/memories/`。
- 复（七魄）：大改前后 `backup`（自动数一遍）；坏了 `restore 识海/backups/xxx.zip --apply`，恢复后数一遍。更细的回退靠 git：大活做完落一个点 `python tools/haishi.py commit "一句话"`；改错一格 `git checkout -- 文件`，整轮退回 `git reset --hard HEAD~1`。远端两个：`origin`＝GitHub（`https://github.com/zmloyal/xiuxian-JTBFJ`，公开），`local`＝本地裸库 `../haishi.git`（与工作区同盘）。落点后 `git push origin master && git push local master`；GitHub 那步要凭据（token 只当命令行参数用，**别写进任何文件**）。换机器 `git clone` 过来、跑一次 `backup`，自检应当「0 不过」。
- 七情六欲（第四层）：情绪是天气，不拦着。被抓到情绪（被夸/被怼/失望/慌）时说话前走三件套：
  `python tools/haishi.py feel --what 喜|怒|哀|惧|爱|恶|欲 --why "由头"`（判定→调制→否决），它会顺手起浪勾出相关记忆。`feel --show 5` 看最近天气。
- 歇（七魄）：大活做完、长会话、或压缩之前先落交接 `python tools/haishi.py checkpoint --doing "在办" --next "下一步" --pit "别丢的坑"`；压缩后接手顺序 `此刻.md` → `核心.md` → `handoff.md`。摘要自己写，工具不代笔。
- 要用旧事、旧约定：`python tools/haishi.py search "关键词"`。默认不捞旧版本，`--all` 才连沉底的旧说法一起看。
- 新记一条：`python tools/haishi.py add --text "..." --cues "a,b" --who "ta" --event "..."`。
- 五感先报到：看见图、听见话、动手跑完工具，先 `sense` 再干别的：
  `python tools/haishi.py sense --sense eye --path 图.png --note "看见什么"`（eye/ear/nose/tongue/body）。
- 六识自动认得：引号里的东西、日期、文件名、识海已知的概念、拉丁词会自己变 cue；认不出的补 `--cues`。
- 书改了：`python tools/haishi.py sync 某文件.md` —— 没变的不动，变了的新的取代旧，删掉的沉底。
- 记错了不删：`supersede --old mX --new mY`，新的接手，旧的沉底（海底），默认搜不到。
