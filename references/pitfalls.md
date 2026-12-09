---
name: pitfalls-reference
description: batch-exam-question-bank 的 Known Pitfalls 血泪清单（41 条）与图文纯净关联模块集成指南。SKILL.md 引用本文件查阅细节。
---

# Known Pitfalls 血泪清单（完整版）

> 本文件由 SKILL.md 拆出，用于按需加载。
> **修改 pitfall 时改本文件**；SKILL.md 只保留阶段索引与最高频条目摘要。

## Known Pitfalls（血泪清单）

| # | 现象 | 根因 | 修法 |
|:---:|:---|:---|:---|
| 1 | Word COM 跑到某文件后**静默挂住**，进程还在但不返回 | 超长路径 / 文档异常，`Documents.Open` 不抛异常 | 先 `copyfile` 到短临时路径；`tasklist \| grep -i word` 监控；`taskkill //F //IM WINWORD.EXE` |
| 2 | 读网盘文件 `[Errno 22] Invalid argument` 或内核阻塞 | 云端占位符 `0x400000` | `GetFileAttributesW` 前置拦截 |
| 3 | 题量虚增 3~5 倍 | 解析卷「A．…故A错」逐行排版 | 禁用「ABCD 行数/4」估算 |
| 4 | `4.2`、`CO₂` 被当题号 | 点号正则无后视断言 | `\.(?!\d))(?!\s*[a-zA-Z₀-₉])` |
| 5 | 同一套卷被拆成两组 | 剥标签后残留 ` - ` 分隔符 | `re.sub(r"[\s\-–—_]+$", "", b)` |
| 6 | 选项渲染成 `A. A. xxx` | `OPT_SPLIT` 已含字母又拼一次 | `opts.append(parts[i+1])` |
| 7 | HTML 图片全裂 | MathType 导出 `.wmf`，浏览器不支持 | `convert_wmf_to_png.py` + `_resolve_media()` |
| 8 | 完形/阅读题干退化成单个 `A` | 纯选项行被误当题干 | `_is_material()` + `shared_material` |
| 9 | 数学小图被当水印误杀 39 题 | 按 `<60px` 判水印 | 只拦 WMF/缺失/零字节；水印改按「跨题重复引用」判 |
| 10 | 英语卷 66 题只有 40 个唯一题号 | 小节题号重置 | 全局 running index + `local_no` |
| 11 | 多学科质检全误报 | `--subject` 只给一个却套用到多目录 | `--dir`/`--subject` 按序一一对应 |
| 12 | 批量改脚本产出 `if cand:/n  ans = cand` 语法错误 | **Bash heredoc 吞反斜杠** + Python f-string 吞 `\n` | **批量改代码用 Edit 工具逐处改，别用 heredoc 拼多行**（见下方「heredoc 铁律」） |
| 13 | 抽取后 `solution.txt` 为 **0 行**，答案全变占位语 | 卷子是「题后紧跟 `解：`」的**题答混排版式**，没有独立【参考答案】分节 | **选卷阶段先试抽**，只保留 `sol_lines > 0` 的卷；混排版需另写 inline 解析分支 |
| 14 | 某几题解析只剩 10~12 字符，G2 阻断 | 切分正则 `\n(?=\d{1,2}[．.、\s])` 命中解析正文【考点】【分析】里的**嵌套编号列表**（如「1．矩形的四个角都是直角」），同题号后被**覆盖** | 同题号保留**内容最长**的一块（`res[n]` / `paper_meta[n]` 都要防覆盖） |
| 15 | 知识点大量退化到默认节点（实测 73%） | 匹配窗口只取 chunk 前 100 字，「概率/二次函数/圆」等关键词落在窗口外 | 窗口放大到 `c[:400]`，实测降到 56% |
| 16 | 期末/期中卷知识点命中率仍低 | 字典只覆盖**单册**（如人教 9 上 21~25 章），期末卷含 9 下/全初中考点（三角函数、相似、反比例函数、统计） | 属**字典范围问题**不是匹配 bug；需扩充字典，勿用假映射凑数 |
| 17 | 公式小图（`√3`、`1/7`、分数）漂浮在题干下方、同一图看似重复 | `para_text` 丢弃行内图位置，`build_papers` 只把图当独立 `img` token 堆在题号之后。实测 `image15.jpeg`(880B)=`√3`，原内联在选项里（`A．（20√3﹣1.5）m`） | `para_text` 在文本流**原位**写标记 `\x01filename\x01`（排除 `w:object` 内 OLE 公式图 + 相邻重复去重）；渲染/落库用 `inline_html()` 还原 `<img>`；整段仅一图的段落归入题图 |
| 18 | 「解析写 B、答案写 D」答案串号 | 解析卷第 N 题的【分析】嵌套编号列表含**别的题号**（如第 4 题分析里出现 `6．…故选：D．`），同号切分后**答案字段跨块沿用** | 选块评分统一为 `(含【考点】, 含【解答】, 块长度)`；**答案必须与胜出块同源**，禁止沿用上一个块的答案；`parse_solution` 用同一评分保证正文与答案同源 |
| 19 | 答案栏 / 解析里出现裸 `\x01imageNN.jpeg\x01` | `ans` / `expl` 未走 `inline_html()` | 答案、解析、题干、选项**四处**都要过 `inline_html()`；HTML 与 JSONL 双端核查残留标记为 0 |
| 20 | 大题内小问编号（如 `1．【答案】`）触发题号倒流，整段长解析反向灌回第 1 题 | `q_map` 盲目按数字行切分，未校验题号单调递增性，把阅读/古诗题的小问序号误当作全卷第 1 题 | 解析器引入**整卷单调递增护栏（Monotonic Question Guard）**：主指针处于第 K 题时，非整卷分节重置下的 `m <= K` 严格视为 K 题下属小问，禁止回退覆盖前面的题目 |
| 21 | 集中答案区（Batch Answer Block）前缀脱靶与错位 | 答案块如 `【答案】9.xxx 10.xxx` 因前缀顶在行首未匹配数字，导致前序小题空转；或人工打字漏前括号（`答案】C`） | 统一替换为 `[【\[]?\s*答\s*案\s*[】\]]?` 容错正则；集中答案块按多题编号解构后回填宿主题目 |
| 22 | 单选题答案被长文解析静默污染，质检门放行（G7 漏洞） | G1 只看非空且非占位词，G2 只看字数 >=15，单选题答案塞入 40 字阅读答案仍被视为“合格” | G7 题型闸门追加**单选题答案强类型拦截**：`qt == 'single_choice'` 时强制 `re.fullmatch(r'[A-F]', ans)`，长文本直接阻断禁止入库 |
| 23 | Word 多题并排排版引发「首题吞图 + 后续丢图 + 混合图注混入题干」 | 出卷人节省版面将多道小题配图并排放置在同一段落，下方配混合图注（如 `第1题图 第4题图 第5题图`），文档物理流将所有图与图注塞入首题，后续题目丢图 | ① `IMG_FIX["move"]` 将图片精准重定向至宿主题号；② `STEM_FIX["drop_body_contains"]` 剔除图注；③ G4.1/G4.2 质检闸门强制拦截题干图注残留及「题干有图词但配图为空」问题 |
| 24 | 多小问大题（古诗/综合性学习/现代文）答案被单行正则截断，篇章材料泄露进解析 | `ans_m = re.search(r'[^\n]+')` 在首个换行符处截断，导致（2）（3）问答案丢失；且随后的大题阅读篇章因无数字编号被误 `append` 进上一题解析 | ① 答案提取采用截止边界 `extract_full_ans`，直到遇到 `【解析】` 或下一个大题标题才截止，完整保留多小问多行答案；② 解析器引入 `SECT_BREAK` 边界，遇到大题/分节标题且已有答案时立即关闭当前题，严禁后续公共篇章材料混入上一题解析 |
| 25 | **整题解析被截断到只剩题干+【考点】**（实测 M012 第 4 题只剩 131 字符，答案全丢） | 按「任意行首数字」切分，而【分析】里的**嵌套编号列表**（`1．矩形的四个角都是直角 … 6．对角线互相平分…`）每行都命中切分点，真【解答】+「故选：D」被切进以 `6．` 开头的碎片块 | 改**顺序感知切分** `split_solution_chunks()`：仅当「题号单调递增 **且** 上一块已含【解答】/【答案】/紧随【考点】/行内含（　　）」才认作新题；否则并入当前题 |
| 26 | 上一题【解答】尚未出现就切块 → 整卷粘连成一坨（实测 M050 第 5 题块 9189 字符，7~10 题全并进去） | 题号规则写成**严格 +1**，而源 docx 本身丢了第 6 题编号（Q5【分析】与 Q6 题干糊在同一段），下一个可见题号直接跳到 7 | 只要求**单调递增**（`n > prev_n`），不要求 `n == prev_n+1`；编号丢失交给孤儿恢复处理 |
| 27 | **源卷整段丢失题号**导致「上一题挂着下一题的答案」（M050 Q5 拿了 Q6 的答案 A，正确应为 C） | docx 里 `6．` 消失，Q6 全部内容并进 Q5 块；Q5 自身在源卷里就没有【解答】 | `_recover_orphans()`：某块含 ≥2 个【考点】**且**下一块编号为 `n+2` → 判定缺 `n+1`；按第二个【考点】往回找最近【分析】行，取其最后一个「后面还有内容」的 `）` 之后作孤儿题干 |
| 28 | LaTeX 版解析卷选择题答案抽成垃圾串（`】解：$\because 2x^{2}-4x=2$`） | `故选：$B$．` 里的 `$` 挡住字母匹配 → 掉到 P2 兜底，`答` 又吃进 **【解答】** 标签本身 | `_RE_CHOOSE` 加 `[\s$]*` 吞 `$`；`_RE_RESULT` 的「答」加 `(?<!【解)` 前置约束；【答案】字母匹配加 `\$?` |
| 29 | 占位答案骗过质检门（静默放行） | 流水线自造的 `（源卷未提供可提取的答案…）` **不在** `qc_gate.py` 的答案占位黑名单里（源码中为 `PLACEH`+`OLDER_ANSWERS` 下划线连写的模块级常量），`ans in <该常量>` 判 False → G1/G11 都不响 | **已修**：`qc_gate` 新增「自造占位串前缀」常量 + `is_placeholder_answer()`（黑名单精确匹配 + 自造串前缀匹配）。判定分层：**空答案 → G1 阻断**；**占位答案 → G11 提示（不阻断）**；占位解析 → G2 仍阻断。理由：多小问解答题结论天然压不成一行短答案，强行截取只会产出 `】解：画树状图得：` 这类垃圾串，诚实留空 + 提示优于假答案 |
| 30 | **语文加点字/着重号与划线丢失**，字词辨析与文言实词题失去考点视觉依据 | `build_papers.py` 的 `para_text()` 只处理了上下标（`vertAlign`），完全未读取 `w:rPr` 下的 `w:em`（`val in ('dot', 'underDot')`）与 `w:u`（下划线），加点词在文本解构时退化为普通纯文本 | ① `para_text()` 读取 `w:em` 并对非空白文字包裹 `<dot>...</dot>`，读取 `w:u` 包裹 `<u>...</u>`（排除空白留白与纯题号）；② `make_html.py` 注入标准 CSS `text-emphasis: dot; -webkit-text-emphasis: dot; text-emphasis-position: under; font-weight: 600;` 完美还原下小黑点；③ `make_jsonl.py` 保留语义化 `<dot>` 标签入库 |
| 31 | **heredoc 里写正则，`\(` 被shell 吃掉** → `re.compile` 报 `missing ), unterminated subpattern` | 用 `<<'PYEOF'`（引号版）确实能防展开，但**Python 字符串字面量里的 `\(` 依然会被 Python 自己解释成转义序列**——真正危险的是「用 heredoc 承载待写入的源码」这件事本身：它绕过了 Edit 工具的原文保真，且报错信息（`PatternError`）指向正则而非 shell，极难定位 | **heredoc 铁律见下方专节**。一句话：**任何要落盘成 `.py` 的代码，一律用 Edit / Write 工具，不用 heredoc** |
| 32 | `enabled=False` 分支漏写 `_ai_gate` 标记，报告说「已跳过」但题目上没有任何痕迹 | 早return 分支只累加 `rep.skipped`，忘了逐题写 `rec["_ai_gate"]={"skipped":...}` | **这是测试发现的真bug，不是测试写错**。任何「跳过/降级」分支都必须留下可追溯标记，否则事后无法区分「质检通过」与「压根没检」。新增降级分支时先写断言：`case("跳过时逐题写入原因", bool(rows[0].get("_ai_gate",{}).get("skipped")))` |
| 33 | **48% 题目解析开头原样重排题干与选项（全库系统性冗余）** | 出卷人习惯在解析卷的每道小题开头先将原题干和选项 copy 一遍，切题流水线全盘塞入 `s["full"]`，导致题库解析臃肿近 90 万字，严重干扰 AI 语义质检 C1/C2（被当成串题误报） | ① 沉淀 `clean_explanation.py`，以【考点】/【分析】/【解答】等真实起点切分，带 15 字安全防护防 G2 阻断；② 5 个 `make_jsonl*.py` 全面打通；③ `clean_and_backup_jsonl.py` 带 md5 备份全库清洗 3097 题 |
| 34 | **公式小图右边与下边多出黑线 + 前端上下错位悬空** | ① Word 里公式截图自带外边框，出卷人通过 VML `cropbottom/cropright` 遮挡黑线，解包丢失裁切元数据导致原黑线暴露；② HTML 渲染缺少 `vertical-align: middle`，默认 baseline 导致分式底边对齐等号底边，公式上浮错位 | ① 编写 `trim_media_borders.py`，智能检测并安全向内裁切 1~3 像素边缘深色黑线，并在 `build_papers.py` 解包完成后自动触发；全库修复 1344 张黑线图；② 所有 `make_html*.py` 注入 `.opt { display: flex; align-items: center; }` 与 `.qstem img, .opt img { vertical-align: middle; }` |
| 35 | **MathType WMF 公式图字符挤压成一团黑块（C005 Q12 等）** | Pillow 默认 Windows GDI 渲染（`SetWinMetaFileBits`）丢失 `TA_UPDATECP` 当前绘图位置语义，导致整条方程式（如 $\text{Fe}+\text{CuSO}_4=\text{Cu}+\text{FeSO}_4$）所有字母与上下标全部绘制在原点 (0,0) 重叠挤死，提高 DPI 无效；解析卷引用 `.wmf` 导致浏览器裂图 | ① 引入高保真自绘引擎 `wmf_gdi_render.py`（提取 `MOVETO`、`EXTTEXTOUT` 及 `dx` 相对字距位移）；② 将 `convert_wmf_to_png.py` 核心切换为优先自绘渲染；③ 沉淀 `batch_fix_squashed_wmf.py`，全库批量自绘修复 912 张重叠挤压公式图与漏转解析图，全库重叠异常彻底清零 |
| 36 | **教辅无“参考答案”字样致答案全空 + 独立段落连续图注引发首题吞图后题丢图（M006）** | ① 很多教辅在同一个 Word 末尾排答案时，直接把卷首标题再打一遍（如 `期末检测题(一)`），未写“参考答案”，导致解包时答案分界线脱靶全空；② Word 原文排版在连续多图下方放连续多行独立图注（`image2` + `第4题图` + `image3` + `第6题图`），切题器因缺少独立 `img` token 关联导致第 4 题吞并两张图，第 6 题丢图 | ① `build_papers.py` 增加复合答案分界判定：在进度 > 35% 后遇到卷头标题重复或 `期末/模拟/单元/检测...[(（][一二三四五1-9][)）]`，且下一行以 `1．[A-D]` 集中答案开头，即刻切入答案卷，成功提取全卷答案；② `make_html.py` 预处理增强支持独立 `img` 媒体的图注匹配与弹出重定向，全卷 7 处并排图注精准归位至宿主题号，题干图注残留彻底清零 |
| 37 | **答案栏被误塞入原卷大实验装置图（C002 Q22）** | 原卷与解析卷存在同名图片（如原卷 `image37.png` 是宽 688 的综合气体制备大图，解析卷 `image37.png` 是高 24 的微型方程式等号条件图）；`make_html.py` 中 `ans` 误调用了处理原卷图片的 `resolve_inline_imgs(ans, pid)[0]`，导致答案行被拼入原卷大图 | 将答案行图片解析统一修正为 `ans = resolve_sol_imgs(ans, pid)`，全量重跑 HTML 渲染，确保答案栏准确引用 `media_sol/` 的微型条件图，原卷大装置图归位回其所属大题 |
| 38 | **原卷氧原子微型小圆图被甘氨酸巨大计算公式图篡改覆盖（C055 Q21）** | ① 原卷 `image24.png` 是尺寸 (55, 53) 的氧原子实心黑圆；② 解析卷刚好也有同名公式 `image24.wmf`（甘氨酸摩尔质量大公式，820×140）；③ 早期解包脚本未严格物理隔离目录，将解析卷的 `image24.wmf` 漏写入了原卷的 `media/`；④ 运行 WMF 转 PNG 时直接在 `media/` 下生成了同名 `image24.png`，硬生生把原卷正版的氧原子小圆图覆盖篡改 | ① 沉淀 `restore_all_orig_media.py`：从正版原卷 docx 的 zip 包无损写回全部正版图片（`image24.png` 恢复为 55×53 实心小圆）；② 扫描全库 `media/`，凡不属于原卷正版清单的泄漏文件（102 个解析卷 WMF 及其派生图），按长期记忆铁律使用 `os.replace` 彻底重命名隔离进 `_trash` 目录（零删除防进程击杀）；③ 重新生成题库与 HTML，题干精准恢复为 `(图中的 ● 表示氧原子，〇 表示氢原子)`，两个小圆符号比例完全一致、优雅居中 |
| 39 | **微型离子公式图被解析卷同名实验大图覆盖并在行内压缩成黑斑（C055 Q17）** | ① 原卷中 `image19.wmf` 是尺寸仅 (25, 15) 的 $\text{Ca}^{2+}$ 微型公式图；② 解析卷恰好有一张同名的四大实验装置大图 `image19.png`（宽 1269px，140KB）；③ 早期解包将解析卷实验大图漏写入原卷 `media/image19.png`；④ 渲染时原卷 `.wmf` 重定向到该同名大图，被 CSS `max-height: 24px` 强行压缩 50 多倍，在行内变成了一块漆黑扁平的微型畸变黑斑！全库共查出 13 张此类大图覆盖微型公式异常 | ① 使用 `wmf_gdi_render` 高保真自绘引擎对原卷真正的 `image19.wmf` 和 `image20.wmf` 重绘生成超清正版 PNG（$\text{Ca}^{2+}$ 尺寸 108×68，$\text{Na}^+$ 尺寸 96×68）；② 批量扫描检测全库所有畸变覆盖图（`ratio > 12` 且原图 > 400px），一键重新自绘还原 13 张微型公式；③ 全量重跑题库与 HTML，题干中 $\text{Ca}^{2+}$ 和 $\text{Na}^+$ 字母清晰锐利、上下标比例精准，与汉字平齐优雅 |
| 40 | **WMF 公式图显示字号参差：有的太小看不清、有的（解析里）巨大（C053）** | ① 自绘 PNG 是 288dpi（96dpi 的 3 倍），原先一刀切 `max-height:24px`：76px 高的 `C+O₂` 与 156px 高的「点燃/催化剂」条件图被压成同高，文字缩到约 8px；② 解析里放宽到 `max-height:120px`，分数/方程式（如 `68/32=x/0.8g`）被放大到 100px+；③ 答案行 28px 上限又让分式缩成蚂蚁 | `make_html_chem.py` 新增 `_wmf_style()`：**按图片自身像素 × 统一系数 `WMF_SCALE=0.36` 等比换算显示高度**（`width:auto`），解析卷上限 80px、答案行上限 56px；原卷与解析卷共用一套规则，字号与正文协调。选项/题干里非 WMF 的实验图仍走 120px 规则。改后需重跑该卷 `make_html` + `make_jsonl` |
| 41 | **多列网格挤压致含图选项隐形/裁切（C053 Q4）** | 选择题选项含装置/流程图时，默认 `.opts` 网格（如 2~4 列）会导致图片容器宽度不足，图片被裁切甚至出现「有内容但视觉看不见」的假象，而只查文件存在的结构质检无法感知 | ① `make_html` 与 CSS 将含图选项自动切为单列堆叠布局（`.opts:has(.opt img) { grid-template-columns: 1fr; }`），并保留 `data-layout="single-column"`；② `qc_gate.py` 新增 **G4.3 选项图片布局检查**：含图选项必须声明单列布局策略，否则提示人工复核窄屏可见性；③ `test_g4_gates.py` 补充回归测试固化防护 |
| 42 | **公式图模糊 + 裂图，且「修好过又复发」（C017 Q26 最典型）** | **三个缺陷叠加**：① `convert_wmf_to_png.py` 工作副本被**更早的旧版本覆盖**（mtime 反而更新！），静默丢掉 `media_sol` 支持与 `wmf_gdi_render` 自绘引擎 → 静默降级到 Pillow GDI，`SetWinMetaFileBits` 丢 `TA_UPDATECP` 使方程式字符全叠在原点（实测锐度方差 106 vs 自绘 5637，**差 53 倍**，`Fe+CuSO₄=FeSO₄+Cu` 糊成乱码）；② 转换器只扫 `media/` 从不扫 `media_sol/`，解析卷公式图从未转换（C017 21 个 `.wmf` 原样进库）；③ G4 只扫 `stem`+`options`，而 49 处坏引用 **100% 落在 `solution.explanation`(35)+`answer`(14)**，`failed=0` 全放行 | ① 转换器改为**引擎多路径发现 + 找不到硬失败（exit 3）绝不静默降级**；扫 `media`+`media_sol`、收 `.wmf`+`.emf`、`--force` 按锐度复检重生成；② `rewrite_refs` 改双前缀且扫全 `papers_root`（原来按「目录名==卷号」过滤，漏掉 `question_bank/` 下的 JSONL）；③ G4 扩到 explanation/answer/shared_material + 新增 **G4.4**（显式 height<16px 阻断）+ `resolve_local_image` 正确解析双目录 |
| 43 | **`_wmf_style` 把未转换的 96dpi 原始尺寸当 288dpi 算，显示高偏小 2~4 倍** | `WMF_SCALE=0.36` 是按自绘引擎 288dpi 产物标定的；但 `.wmf` 未转换时 `_png_size()` 只能读到 96dpi 原始尺寸 → 同一系数算出 **12~13px**（应为 27~56px），字号折算 ≈7px 人眼不可读 | 转换必须先于渲染；`convert_wmf_to_png.py` 完成后**必须重跑 `make_html`** 让高度按新 PNG 重算。只跑转换不跑渲染 = 高度仍按旧图 |
| 44 | **G4 用 `basename(src)` 解析路径 → `media_sol/` 图片全误报「文件缺失」** | `os.path.join(media_dir, os.path.basename(src))` 把 src 里的 `media_sol/` 前缀丢掉了，一律当 `media/` 找 → 修复后 C017 出现 47 处**假阻断** | 新增 `resolve_local_image(src, media_root)`：按 src 自带前缀解析；前缀缺失才依次试 `media/`→`media_sol/`。同时 `media_dir` 语义从 `<pid>/media` 改为 `<pid>/`（双目录的父目录） |
| 45 | **★★★答案/解析整段灌进题干，学生端直接看到答案（G1~G12 全放行）** | ① `promote_sol_source.py` 只丢**答案标签那一行**，标签之后的 `(2)③` 与【详解】仍被 append 进题干流；② `parse_paper` 的 `ANS_BLOCK` 只匹配「整行只有【答案】」的集中答案区，匹配不到合订本**逐题内嵌**形态。实测 **144 题**中招（C016 整卷 30 题） | ① 命中答案区标签后置 `in_sol`，整段跳过直到下一题号；② 循环内识别答案区起始标签 → `push_q()` 并跳过。**判据必须方括号紧包**（宽松式误伤 `【分析交流】`）。⚠️ **英语卷禁用此法**：答案区与下节真题无可靠边界，实测 E006 86→63 题（阅读真题被吞），英语一律走 `fix_answer_leak_surgical.py` 外科式。详见 6.29 |
| 46 | **VML 组合图 `v:group`：`o:spt=6` 线条图形渲染不出来，图形选项塌成一张糊图** | **症状**：图形选择题（如「下列各图中，是中心对称图形的是」ABCD 四个图形选项）在 HTML 里塌成 1~3 张复合大图，看不出四个独立选项，个别图带「图11.3.1」水印。**实测 M002 Q5**：docx 里 15 个 `v:shape` = `t75×3`（真位图）+ `t202×4`（ABCD 文字标签）+ `t6×8`（**线条**，带 `flip:x`/`rotation:315`/`rotation:90;flip:x y`，用折线拼圆环/放射纹）。渲染只拿到 `t75` 的 3 张位图，`t6` 全丢→ 4 个选项只剩 3 张糊在一起的图。**成因不是抽取 bug**：`compatibilityMode=11`（Word 2003 兼容模式，源 `.doc` 是 OLE2 二进制格式 `d0cf11e0a1b11ae1`，DrawingML 时代之前绘图只能存 VML），全目录 18 套卷一致；`w:drawing`/`a:blip`/`mc:AlternateContent` 均为 0 | **禁止**用 Word COM `CopyAsPicture` 导出（已实测：对嵌套 group 支持不全，12 张导出里只有 1 张画出内容，且 `GroupItems(i).Select()` 选中的仍是整个 group）。**唯一可行**：从真位图裁切（`image15.png` 内含五角星/风车/三叶风车三图，可裁成A/B/D）；或换 PDF 源抽矢量。**影响面极小**：18 套卷仅 2 套含 `v:group`，且试卷16 的 group 内全是真位图可正常抽取。⚠️ **禁止直接删图**——真实位图只有 3 张，删后4 选项塌成 1 个，比现状更糟。详见 6.30 |
| 47 | **作图题解析图缺失与数学解析裸图片名残留未渲染（G1~G12 全放行漏洞）** | ① 流水线 `build_papers` 对解析版设 `want_media=False`，导致解析作图完成图从未解包；② `make_html` 的 `parse_solution` 丢弃 `[[IMG` 占位行；③ 数学卷中抽取出的 `imageNN.jpeg` 残留在解析纯文本中未转为 `<img>`；④ G4.2 只查题干(`stem`)，完全不查解析，导致解析写着「如下图所示：」却 0 张图的题目全量放行（物理 271 题、数学 114 题中招） | ① `build_papers` 对解析版开启 `want_media=True` 且解包至 `media_sol/` 独立目录；② `make_html` 捕获 `[[IMG` 并经 `resolve_sol_imgs()` 还原为 `<img class="sol_fig" src="media_sol/...">`；③ `make_jsonl` 同步自动注入解析图；④ `qc_gate.py` 新增 **G4.5 解析答案丢图拦截（阻断）**：强指示看图或裸图片名残留且解析无配图时直接阻断入库。 |
| 48 | **教辅分栏标题横幅图误当题图/解析图灌入前端（如「B 能力提升」广告图假象）** | 教辅排版中「A 基础巩固」「B 能力提升」「C 拓展探究」等栏目横幅单独成行夹在大题小题之间；切题器遇到下一题号前，默认把非题号的独立图片 token 追加进上一题解析末尾；水印模块只拦扁长条（ratio 6~15），此类横幅（ratio 3.0~4.5）被漏过并随题发布 | ① `strip_watermark_images.py` 扩充 `is_section_header_banner`（宽高比 3.0~4.5、高度 110~170、检出底部分割横线）自动识别并归档剥离；② `qc_gate.py` 新增 **G4.16 教辅分栏横幅图拦截（阻断级）**，严禁此类装饰横幅进库；③ 全库同步清洗线上 Turso 与本地镜像，绝不再犯 |

### 🔥 图形选项类题目：为什么不能靠"数 shape 节点"判断可行性（2026-10-06 补充，连错判两次）

判断一道图形选择题**能不能自动抽取**，必须三查，缺一不可：

| 查什么 | 怎么看 | 为什么 |
|:---|:---|:---|
| ① 形状类型 | `v:shape/@type` → `#_x0000_tNN` + `o:spt` 编号 | `t75`=图片框（有真图）、`t202`=文本框（字母标签）、`t6`=flowChartConnector（**线条，无位图**） |
| ② 形状数据 | `v:shapetype/@path` 的**指令串**（如 `m,l,21600r21600,xe`=折线） | ⚠️ **path 指令写在 shapetype 上（全文共用一份），不在 shape 上**——查错对象会误判成"无图形" |
| ③ 坐标去重 | 按 `style` 的 `left/top/width/height` 分组统计 | 同坐标多次出现 = 嵌套 group 的重复残影，不是多个独立图形 |

**我在这题上连错两次**，都是只看了单一维度：

1. 第一次只看**节点数**（15 个 shape）→断言"12 个纯矢量图形（五角星/风车/圆环/三叶风车）"
2. 第二次只看**顶层 `v:imagedata`** → 断言"源卷只有 1 张图"
3. 第三次查 `path.v` 长度为 0 → 断言"t6 全是空壳"

真相是 `t6` 的绘制数据在 `v:shapetype` 上（`path="m,l,21600r21600,xe"`），且 `path.v` 属性本身在这类 shape 上根本不使用。**三次都是观测方法出错，不是数据出错。**

⚠️ 附带一条：`alt="点击放大"` 是学科网题库缩略图的标配，说明背后另有大图——删图前必须先确认大图存在，否则无法回溯。

### 🔥 公式图链路：守门员与防复发（2026-10-05 新增，必读）

「修好过又复发」的根因从来不是修复不彻底，而是**没有回归校验**。修完必须跑这两个守门员：

```bash
# ① 公式图守门员：磁盘事实体检（未转换/残留引用/糊图/过小显示）
python scripts/check_formula_image_gate.py --strict --sample 0   # 0=全量检

# ② 脚本副本漂移守门员：防「修复被旧副本静默覆盖」
python scripts/check_script_drift.py
```

**判据要点（都是实测踩出来的）**：

| 指标 | 阈值 | 说明 |
|:--|:--|:--|
| 锐度（拉普拉斯方差） | `< 400` 判糊图 | 自绘产物 3000~10000；GDI 降级产物 2~150 |
| 内联图 `height` | `< 16px` 阻断（G4.4） | 12~14px 时字号折算 ≈7px |
| 锐度抽检范围 | **只查同目录有同名 `.wmf` 的 PNG** | 不限定会误报 79 处（纯白占位、装置照片、几何图） |
| 排除项 | 墨迹<0.5% 或 `std<8` 跳过 | 卷首纯白占位 `uniq_gray=1`，锐度恒 0 但不是公式图 |
| EMF | **不参与锐度判据** | EMF 走 GDI 合法降级（无 TA_UPDATECP 问题），「高温」等图锐度天然低但清晰可读 |

**三条铁律**：
1. **降级分支必须留痕** —— 找不到高保真引擎宁可整批 `failed`（exit 3），也不产出「转换成功但糊掉」的 PNG。静默降级正是复发的温床。
2. **mtime 新 ≠ 内容新** —— 判定脚本新旧必须比对**关键修复标记**（`check_script_drift.py` 的 `MARKERS`），不能看时间戳。
3. **闸门要覆盖全部承载字段** —— 只查 `stem`/`options`，解析栏的污染会 100% 漏检。

**转换后必须重跑渲染**：`_wmf_style` 按 PNG 实际像素算显示高度，只转换不重跑 `make_html`，高度仍按旧图算。


### 🔥 heredoc 铁律（2026-10-04 补充，连正则也不能用）

**铁律：任何要落盘成 `.py` 的代码，一律用 Edit / Write 工具，禁止用 heredoc。**

原因不是"shell 会展开变量"这种老生常谈——`<<'PYEOF'` 引号版本来就能防展开。
真正的原因是**heredoc 承载源码时有两层独立的转义地狱**：

```bash
#❌ 危险：heredoc 里塞 re.compile
python - <<'PYEOF'
import re
rx = re.compile(r'(_run\(None, _rec\(.*?\)\)\)\)')   # ← 这里 \(
PYEOF
# 实测报：re.PatternError: missing ), unterminated subpattern at position 0
# ↑ 报错指向「正则写错了」，实际是源码没按你想的传进去
```

两层转义各自吃掉一点：
1. **shell 层**：不加引号的 `<<EOF` 会展开 `$var`、反引号、`\`；加引号能防住，但**你得记得加**。
2. **Python 字符串层**：`r'...'` 里的 `\(` 会被Python 当转义序列处理；写 `"\("` 更是直接被吞成 `(`。
3. 两层叠加后，报错发生在 `re.compile`，**离真正的错误现场隔了两层**，人几乎不可能反推到「是 heredoc 干的」。

**2026-10-04 实测经过**：本想用 heredoc 批量修正测试文件里的括号错位，
结果 `re.PatternError` 直接把脚本炸掉，排查后才发现是heredoc 吞了正则的 `\(`
——而同一次任务里，**用 Edit 工具改同样的内容一次就过**。

**允许用 heredoc 的场景**（都不落盘成源码）：
- 跑一次性的一次性统计/探查（`python -c` 或短 heredoc，只输出到 stdout）
- 写日志/报告等无反斜杠的纯文本
- 批量执行**已有的**脚本（`for f in *.py; do python $f; done`）

**判断口诀**：这段代码会不会变成仓库里的一个文件？会 → 用 Edit / Write。

### 落库前后必跑的两条自检（实测能抓出上表 #17/#18）
```python
# 1) 答案一致性：用解析正文的「故选X」反查 answer 字段
f = re.findall(r'故选[：: ]*([ABCD])', rec["solution"]["explanation"])
assert not f or rec["solution"]["answer"] == f[-1]
# 2) 残留标记 + 图片分布
assert '\x01' not in json.dumps(rec, ensure_ascii=False)
```

### 选卷 SOP（实测有效，数学 9 年级）
1. 过滤 `n_wmf == 0`（避开浏览器不可渲染资源，历史成功批次全部满足）。
2. `build_papers.py <PIDs...>` 试抽 → **只保留 `solution.txt` 非空者**。
3. `make_html.py` 渲染 → `make_jsonl.py`（内建 G1~G12 + 自动 `sync_todo`）。
4. 沙箱默认 `python` 无 `lxml`；用 `C:/Users/zy/.workbuddy/binaries/python/envs/default/Scripts/python.exe`。

### 6.25 填空位渲染抽到共享层 `blank_render.py`（五科通用）
**架构**：`D:/zy/test/blank_render.py` 是共享层（与 `answer_extract.py` / `qc_gate.py` 同级），
各科 `make_html.py` 统一 `from blank_render import mark_blanks, mark_blanks_html_esc, BLANK_CSS`。

**各科空白形态实测（绝不能照搬化学那套）**：

| 学科 | 主要形态 | 例 |
|:--|:--|:--|
| 化学 | 全角空格 `　` | `（1）写出仪器名称：①　 ；②　 。` |
| 数学 | 全角空格，**几乎都在选择题答题括号里** | `下列事件…是（　　）` |
| 物理 | 全角空格 + 半角 4 空格 | `灯     发光` |
| 英语 | 原生半角下划线 `____(自然的)` | `It's _____(自然的) to forget…` |
| 语文 | 半角空格 `(     )` 注音位、全角空格 | `（1）轰鸣(     )` |

⚠️ **头号陷阱：数学/物理的 `（　　）` 是选择题答题括号，不是填空位**（实测 158 + 360 处）。
「见空格就画线」会把这些括号全画成下划线。排他判据 `_is_choice_only()`：
**题干内只有唯一一处空白 且 位于末尾** → 判为答题括号，整体跳过。
（真填空题一定有多处、或不在末尾：`（1）…①　 ；②　 。`）

**三条排他规则**：
1. 选择题答题括号 `（　　）` 位于题干末尾且全文唯一 → 跳过；
2. 英语原生 `____(中文括注)` 属原文 → 先 stash 再还原；
3. 半角空格需 ≥4 个才算填空位（≥2 会误伤正常排版空格）。

⚠️ **class 名必须用 `fillline`，不能用 `blank`** —— 英语已有 `.qstem .blank`
（完形填空的灰色提示文字），撞名会把下划线样式冲掉。

⚠️ **`esc()` 转义顺序坑（第二次踩）**：`esc(mark_blanks(s))` 会把 `<u>` 转义成字面文本。
必须用 `mark_blanks_html_esc()`（内部：先转 `____` 占位 → 对文本段 `esc` → 再把占位换回 `<u>`）。
数学已有 `inline_html()` 封装可复用；物理/语文/英语原本只有裸 `esc()`，已全部改掉。

**验收**（`audit_blank_all.py`）：跑 `blank_render.py` 自测 8 条回归 +
统计各科 `u class="fillline"` 与残留 `（　　）` 数量。当前：化学 709 / 数学 821 / 物理 601 / 英语 741，
选择题答题括号全部保留未被误伤。

### 6.26 英语题组拆分（已修，四个独立根因）
英语有 3 类版式会把多道小题并进一道，G7 判「选项字母重复」。逐个击破：

**① 硬编码题号上限（E007，47 → 78 题）**
```python
# ❌ 这里曾写死 int(m_q.group(1)) <= 50
# ✅ 扫一遍流取真实上界
_max_qnum = max(..., key=lambda t: int(m.group(1)))
if m_q and int(m_q.group(1)) <= _max_qnum and not INSTR_RE.search(v):
```
E007 真实题号到 88，写死 50 导致完形 51/52 被排除，选项全灌进第 50 题（12 个）。

**② 无题号大题区：七选五/还原句子（E008）**
题号 `26~30` 内嵌在短文的 `___26___` 里，选项 `A~E` 是**共享词库**（5 个，合法）。
新增 `split_english_zone.py`（改写 `orig_stream.json`，先备份）→ 标记 `__ENG_ZONE__`，make_html 侧消费：
```python
if v.startswith("__ENG_ZONE__"):
    push_q(); cur_q = {"local_no": 0, "shared_options": True, ...}
if cur_q and cur_q.get("shared_options"):
    m_o = re.match(r"^\s*([A-E])[．.、]\s*(.+?)\s*$", v)   # 收集词库
```
⚠️ 区头过滤必须加「区内有 `___NN___` 内嵌题号」这一条，否则普通 Passage A/B 阅读题（有独立题号）会被误当大题区。

**③ 题干里的「A.」被误当选项（E014）**
题干「…has the same meaning as Sentence **A.**」被 OPT_SPLIT 切出空壳 `A.`，选项变 5 个。
```python
# ❌ (?=(?:^|[\s　])([ABCD])\s*[．.	])        # 字母后可不跟内容
OPT_SPLIT = re.compile(r"(?=(?:^|[\s　])([ABCD])\s*[．.	]\s*\S)")   # ✅ 必须跟非空白
```

**④ 解析卷切题不校验题号单调性（E008）**
`re.split(r'
(?=\d{1,2}[\.．\s])')` 会让 `Passage A` 落在两个题号之间，
最后一题吞掉整节剩余内容（实测 Q26 的解析块塞进 93 行）。→ 题号必须递增，倒序/无题号残留并回上一题。

**⑤ 答案集归属：一份 solution.txt 有多组答案键（E008 有 5 组）**
```
6~15 / 16~20 / 21~25 / 26~30 / 56
```
`mapping.load_parsed_meta` 原本把答案压成扁平 dict，无题号大题区（local_no=0）取不到就报错。
必须记录**组边界** `sec_ans_groups`，大题取**最后一组**：
```python
sec_ans_groups.append([(int(qn), a) for qn, a in pairs])   # 每条答案键一组
if local_n == 0 and sec_ans_groups:
    ans = "；".join("%d.%s" % (k, v) for k, v in sec_ans_groups[-1])
```
⚠️ 不能用「从 max 往下的连续段」——会串进 6~30 整段；也不能用固定窗口 `top-5`——会多带上一组的尾巴。
配套：`make_jsonl` 里 `shared_options` 的题要**跳过 extract_answer / 题号兜底二**（解析块是整节，会抓到别的 section 的答案），
答案只走兜底三；`content.shared_options` 落 JSONL，`qc_gate.check_answer_consistency` 见此标记直接 return
（G12 的「答案含整节答案键」对七选五是**合法**的）。

**⑥ 源卷印刷错误也要兜（E019）**
E019 第 30 题第 4 个选项原卷误印为 `A.`（应为 `D.`）→ G7 判字母重复。这类是**数据错误不是代码错误**，
在 `orig_stream.json` 里定点修正并留 `.bak`。

**效果**：英语 20 套 1135 题全绿。E007 47→78 题、E008 33→39 题、E014 46 题、E019 44 题。


### 6.27 媒体边缘黑线静默漏检 + 位图套用矢量 dpi 系数（2026-10-09 M437 事故，两个问题同出一卷）

> **完整判据、代码与验收口径见 SKILL.md 「6.38 媒体边缘黑线」与「6.39 位图不得套用矢量 dpi 系数」。**
> 本节只记事故形态与「下次怎么一眼认出」。

**用户一句话报了两个问题**：「数学 M437 所有截图右边和底部都多出一条线，且答案里的公式图太小」。
两个问题**根因完全不同**，且**都是 G1~G4.5 全部照常通过**的静默缺陷。

| # | 现象 | 根因 | 为什么闸门抓不到 |
|:--|:---|:---|:---|
| 1 | 121/121 张图右/底各 1px 纯黑线 | `build_papers.py` 里 `from trim_media_borders import ...` 因模块**不在 work 目录**而 ImportError，被 `except ImportError: clean_media_dir = lambda d: 0` **静默降级为空操作** | G4 只查「文件存在/可渲染/非零字节」，G4.4 只查「显示高度」，**没有任何闸门看像素内容** |
| 2 | 答案区 89 处公式图被压到 `height:16px`（源 36px），同一张图在题干区却正常 | `_bitmap_inline_style()` 把 **WMF 的 288dpi 系数 0.36** 套给了**所有位图**；docx 直取的源位图像素≈文档尺寸，应 1:1 | G4.4 的下限恰好是 16px，**16px 刚好卡在阈值下沿** → 判为「合格」 |

**下次怎么一眼认出**：

```bash
# ① 黑线：任取一张图，看最后一列/最后一行是否 100% 深色，且内侧一行干净
#    全卷通杀 + 只黑右下 = Word crop 丢失，不是图形边框
# ② 尺寸：同一张图在题干区与答案区显示高度不一致 = 两套缩放语义，必有一处错
grep -o 'height:[0-9]*px' <PID>.html | sort | uniq -c | sort -rn | head
#    大量同一个偏小值（如 16px）扎堆 → 疑似被统一乘了 0.36
```

**两条已固化的防复发机制**：

1. **接线硬失败**：五科 `build_papers.py` 全部接入 `trim_all_media()`，且 `import` 失败即
   `SystemExit(3)`；启动模板补上了 `cp $SK/*.py work_<subj>9_scan/` 里漏掉的
   `trim_media_borders.py`（这一条正是「模板越全越安全」的反例：模板少一个文件，
   而代码里又写了静默兜底，两者叠加就是整卷静默带病入库）。
2. **新增 G4.6 闸门**：与修复器**同源同参**（阈值 0.98 + 只裁右下 + 四边框护栏），
   实测对 M437 原始 121 张 `both=118 / only_trim=0 / only_gate=0`；闸门只读不修。

**顺带修掉旧版修复器的三处自伤**（已写入 SKILL 6.38）：大图豁免护栏（按绝对尺寸一刀切）、
阈值过宽 `0.70`（实测把 `M437 image23/80/82` 的**真实内容**裁掉 1px）、以及上下左右全查
（Word crop 语义只裁右下）。**「修复器把图改坏了」比「没修」更难发现** ——
所以修复后必须做「修复前后尺寸比对：每张最多右/底各 −1px」。

---

## 图文纯净关联模块 (Ad Filter Module) 集成指南

在流水线 Phase 6 中，已标准化集成 `ad_filter_module.py` 处理机制，保障题库中的“黑灰产/教辅引流水印”（特别是伪装为配图的二维码）被自动斩断，同时智能提取题干中的“如图”等锚点信息进行图文自动映射。

### 功能说明
- **拦截广告图片**：基于长宽比（0.95~1.05 正方形特征）、文件体积等多维度复合判断（模块具备扩展 OCR 能力的空位），主动拦截夹杂在 `STEM` 与 `EXPLANATION` 中的无关二维码配图。
- **净化引流文本**：内置强制正则列表（如：`老师，您好！感谢您下载使用`，`扫码获取`等），在文本最终落盘前全局清洗。
- **智能化资产挂载**：在 `JSONL` 产出阶段，提取纯净的 `<img>` 标签，解析题干中的锚点（`如图`、`见右图`等），动态构建 `content.assets` 数组（携带 `url`, `anchor`, `position` 字段），并移除原文富文本中生硬的 `<img>` 标签，以便在前端更灵活、合规地渲染。

### 如何在脚本中调用

#### 1. 接入 `make_html.py` (清洗预览页静态文件)
```python
import sys
sys.path.append(r"C://Users//zy//.workbuddy//skills//batch-exam-question-bank//scripts")
from ad_filter_module import process_html_content

# 在写入 HTML 之前，拦截整个 DOM：
html_content, ads_removed_count = process_html_content(html_content, paper_media_base_dir)
with open(out_path, "w", encoding="utf-8") as f:
    f.write(html_content)
```

#### 2. 接入 `make_jsonl.py` (清洗落库题干/解析并构造 assets)
```python
from ad_filter_module import process_jsonl_content, clean_ad_text

# 题干清洗与图文数组生成
cleaned_stem, assets, removed_count = process_jsonl_content(item['content']['stem'], paper_media_base_dir)
item['content']['stem'] = cleaned_stem
item['content']['assets'] = assets

# 解析纯文本清洗
item['solution']['explanation'] = clean_ad_text(item['solution']['explanation'])
```
该机制保证了最终存入 Turso 的试题是完全干净、合规、脱水、高可用结构化的，直接免去人工审核压力。

---

## #44 非客观题混入伪选项致下游题型误判（★ 2026-10-28 第4题事故，Q_CHEM9_009C9F13C5）

**现象**：化学 10 分综合实验探究大题在试卷打印或机考端被强行作为单选题渲染，且选项 A/B/C 内容错位荒谬（为第 3 小问里的事例文字，如“食品在冰箱中保存”）。
**根因**：
1. 切题/选项抽取逻辑在扫描时，将综合题小问中列举的事例（A、B、C）误判为整道大题的客观选项；
2. 历史清洗逻辑在 `RecordBuilder` 构造单题时，未对非选择题（`short_answer/fill_blank/calculation/experiment_essay/essay`）的 `options` 做防御，原样落库为非空；
3. 下游组卷与渲染层（`smart-paper-service` / `exam-utils.ts`）存在“options 非空且 length >= 2 即推断为选择题”的回退逻辑，导致大题被永久改写为 `choice`。
**修法**：
1. `qc_gate.py` G7 闸门升级：断言非选择题必须 `len(opts) == 0`，违者直接阻断（`G7_NON_CHOICE_HAS_OPTIONS`）；
2. `record_builder.py` 构造层自愈：非客观大题若传入 options，自动甄别真伪——子问事例伪 options 强制清空并留痕 `options_purged: True`；
3. 动态负样本注入 `FP_NON_CHOICE_PSEUDO_OPTIONS_INTRUSION`，大模型生题时强制小问选项内联至 `stem`，顶层 `options` 恒为空。

---

## #45 缺图题严禁手绘 SVG 与去图化魔改，坚决下架淘汰（★ 2026-10-28 第7题事故，多菲立规）

**现象**：题目题干明确写有“如图所示”，考查图表信息提取（如元素周期表方格与原子结构图），但在页面展示时配图缺失/白屏。生题或修复时容易滑向两个极端投机取巧：① 试图手写 SVG 矢量图形替代原图；② 试图将图形参数直接魔改成题干文字描述（去图化）。
**危害与定性**：
1. 手写 SVG 缺乏通用排版基准，跨端极易缩放错位，且维护成本极高；
2. 看图题考查的核心是学生的“识图、读图与信息提取能力”，擅自魔改成文字描述题严重破坏了试题测验信度与考查维度，掩盖了真实资产缺失问题；
3. 多菲立项铁律：**“不绘制除公式以外的图形，不可将图形文本描述去图化！缺图即残缺，残缺即下架！”**
**修法**：
1. `qc_gate.py` G4 闸门强拦截手写 `<svg>` 标签；
2. 对 Turso 题库中 311 道无配图且显式依赖图形的题目，一律执行硬性下架淘汰（置 `status='deprecated'`，移出可用组卷池）；
3. 组卷系统启动智能候补自愈：从题库中挑选同考点天然纯文本真题 1:1 汰换补位。

---

## #46 行内图缺 `qb-inline-formula` 护栏 → 前端强制断行 → 版面错乱（★ 2026-11-09 C019 事故，多菲报障）

**现象**：后台「试题流转明细」里，化学九年级第 24 题（Q_CHEM9_0F7507B449）题干被切成三段：
`②若各装置的连接顺序是：〔a→b→c→d 图〕，那么F装置内导管〔（〕"b"或"c"〔）〕应该…`
中间凭空竖出两个**巨大括号**，行内公式图也独占一行居中，文字被拦腰截断。

**根因链（数据侧 → 渲染侧，两段必须同时成立才会错乱）**
1. **数据侧**：题干/解析文本流里的 `<img>` 只写 `class="inline-img"`，缺 `qb-inline-formula` 护栏；
2. **渲染侧**：`dofee2/lib/mathtext-core.ts` 的 `isExplicitDiagram` 判定含
   `(classAttr.includes('inline-img') && !classAttr.includes('qb-inline-formula'))`
   → 判成「题目主插图」→ 输出 `class="qb-inline-img"`；
3. **渲染侧**：`dofee2/app/globals.css` 的
   `.math-rendered-content img.qb-inline-img { display:block; margin:0.5rem auto; }`
   → **行内元素被强制断行居中** → 版面错乱。

**⚠️ 孤儿门禁教训**：`qc_gate_image_layout.py` 里的 G14.4 早就写了这条规则，
但该文件**从未被任何流水线入口调用** —— 规则写得再对，没接线等于零。
现已以 `G16` 形式并入主门禁 `qc_gate.check_record`，并同步接入 `BLOCKING` 集合。

**修法**
1. **生成侧**：行内小图一律带 `qb-inline-formula`，样式用相对行高（em），禁用 px 压制；
2. **存量治理**：`scripts/fix_inline_img_guard.py --apply`（复刻前端判定逻辑，补护栏）；
3. **闸门**：`scripts/qc_gate_inline_img_guard.py` 的 G16.1/G16.2 阻断。

**避坑**
- 选项区**不补**护栏（前端 `isOption` 通道接管，补了反而把选项大图压成 2em）；
- 已带 `display:block` 的标签**不动**（有意为之的独立大图）；
- 声明高度 ≥ 100px 的**不动**（前端 `isLargePxDiagram` 阈值 100px，按大图渲染合理）。

---

## #47 MathType「纯标点括号」碎片必须还原为文字（★ 2026-11-09 C019 事故第二层）

**现象**：MathType 把「（」「）」等纯标点**单独导出成矢量图**，转码 PNG 后只剩 36×68 窄条碎片。
语义上是文字标点，却以图片入题；前端按 `max-height:28rem` 放大到近 450px 高 → 巨大括号凭空而立。

**✅ 三重闸门（任一不过即不还原）**
1. **厂商闸门（决定性）**：源 WMF 含 `Apps-QBMA` → MathType，允许还原；
   含 `Design Science, Inc.` → 老版 Equation Editor，**绝不还原**；
2. **几何闸门**：填充率 < 0.40（细笔画）且高宽比 > 2.0（细长）；
   实心小圆块（fill ≥ 0.40）几何上无法与「间隔号 ·」「小数点 .」区分，一律不还原；
3. **形状匹配**：多字体多字号灰度互相关 + IoU，最佳与次佳拉开差距；括号另做开口方向验证。

**⚠️ 厂商判据的优先级陷阱**：老版 Equation Editor 的 WMF 里**也会出现 `MathType` 字符串**
（字体名/类名残留），真正的厂商标识是 `Design Science, Inc.`。
**必须先判 DesignScience，再判 MathType**，否则抛物线碎片会被误还原成括号。

**⚠️ 形状匹配单独用会误判**：M095 的抛物线曲线碎片与真括号的 ASCII 点阵几乎一致
（都是 11×38 细长弧线、填充率 0.26），**只有厂商闸门能把它们分开**。

---

## #48 整幅题图被压成 35px 行内小图（★ 2026-11-10 物理/数学/化学大图专项治理）

**现象**：全库扫描发现 311 道题目（含物理 P091、化学 C093/C094、数学 M168 等）的整幅独立题图（如 745×390 的水肺图、522×414 的吸热实验图、468×394 的洗衣机插座图、131×120 的几何题图）被加上了 `max-height: 1.8em` 或 `2.2em`（约 28~35px），在移动端/大屏中被活生生压成只有指甲盖大小的不可读行内微雕，且独立配图区 `svg_diagram` 为空！

**三大根因链**
1. **生成端二分假设断层**：流水线（`make_html*.py`）误以为非 WMF 的图片（PNG/JPEG）全都是行内小符号，无差别给位图套上 `display:inline-block;max-height:1.8em` 并贴上 `inline-img qb-inline-formula` 类名，忽略了教研员截图插入的电路图、装置图、几何图也是 PNG 位图！
2. **入库端类名死锁阻断**：`push_turso_hub.py` 在提取题干独立大图时，判定若带 `qb-inline-formula` 或 `max-height:1.8em` 则认定为行内公式，**严禁提取到 `svg_diagram`**！导致题图无法进入独立配图卡片，被死锁在题干文字流中强行压制！
3. **物理解析尺寸误判与质检门禁跨目录寻图 Bug**：
   - 物理尺寸表 `sol_fig_sizes.json` 记录的是 WMF 栅格化前的 Word 逻辑磅值（如 31pt），误命中 `sz[1] <= 64`，把 552×128 的长条大算式压成 2.2em（35px）；
   - `qc_gate.py` 的 `_resolve_media_file` 曾固定按 `("media", "media_sol")` 顺序寻图，当解析图与题干图同名时误跨目录读取，产生大量假阳性。

**✅ 治理与长效防线**
1. **黄金分流判据（make_html*.py 统一）**：
   - **独立大图（Block Figure）**：物理尺寸 $w \ge 100 	ext{ and } h \ge 100$ 或 $w 	imes h \ge 15000$，或整段独占纯图 $	o$ 走 `class="qb-block-figure"`（或 `qfig` / `sol_fig`），样式为块级大图 `display:block;margin:8px auto;max-width:100%;height:auto;max-height:480px;object-fit:contain;`；
   - **多层分式公式（Display Formula）**：高 60~160px 的宽长条算式 $	o$ 放宽为 `max-height: 4.5em`（约 72px），确保双层分式字号可读；
   - **单行公式/小符号（Inline Formula）**：$h < 60 	ext{ and } w \le 420$ $	o$ `class="inline-img qb-inline-formula"`，样式 `max-height: 2.8em`。
2. **入库端解耦（push_turso_hub.py）**：显式优先识别 `qb-block-figure`、`qfig`、`sol_fig`，自动注入 `svg_diagram` 并从文本流剥离。
3. **门禁防护（qc_gate.py）**：`_resolve_media_file` 严格按 `src` 显式子目录前缀寻图，G4.4 拦截任何原图 $\ge 100	ext{px} 	imes 100	ext{px}$ 却被压制在 35px/2.2em 的违规图。
4. **存量自愈**：`scripts/heal_crushed_diagrams.py --apply` 一键完成全库大图解绑与注入。

---

## #49 跨卷旧 PNG 残留未覆盖 WMF + 句中公式剥入 `svg_diagram` + 【解析】截图/卷头横幅混入题面（★ 2026-12-10 `M182#Q1 Q_MATH9_11B0CB0269` 全库治理）

**现象**：数学九年级选择题 `Q_MATH9_11B0CB0269` 题干变成 `方程的根是（ ）`，题干主配图变成「课时同步检测 班级：____ 姓名：____」横幅，A/B 选项配图变成红字【解析】截图（还是随机事件解析），C 选项 URL 带有同卷其他题的 QID（`Q_MATH9_199F105A03` / `Q_MATH9_7DEF2E327C`）。

**五大根因**：
1. `build_papers.py` 解包前未归档/清理既有 `media/`/`media_sol/`，复用 PID 时旧卷 `.png` 残留与新解包 `.wmf` 并存；
2. `convert_wmf_to_png.py` 只按尺寸/白底判断 `is_junk`，未检查 `wmf_mtime > png_mtime` 倒挂，且高不足 350px 的横幅/解析长条逃过膨胀拦截，直接跳过转码；
3. `.venv` 缺失 `rapidocr_onnxruntime` 导致 `strip_watermark_images._get_ocr()` 静默失效，且缺乏「【解析】截图误入题干/选项」与「课时同步检测」卷头横幅拦截；
4. 旧版 `make_html` / `push_turso_hub` 将同行句中较大公式图误标 `qb-block-figure` 并剥离进 `svg_diagram`，导致全库 579 题题干公式被抽空；
5. `push_turso_hub` 用卷级 `task_key` 建媒体任务表且 `rewrite_qid_scoped_urls` 正则误写 `\\d`/`\\s`，致同卷共享 `imageN` 互相覆盖 QID（543 题跨题引用）。

**根治防线**：
1. 全学科 `build_papers.py` 解包前强制调 `trim_media_borders.retire_paper_media_dirs()` 原子归档旧媒体；
2. `convert_wmf_to_png.py` v2.2.0 新增 WMF `mtime` 倒挂必重转 + 小 WMF 膨胀为横幅/解析长条必自愈；
3. `strip_watermark_images.py` v1.4.0 修复 `.venv` OCR 回退、扩充横幅/整页二维码广告 MD5 并新增 `check_solution_screenshot_image()`；
4. `qc_gate.py` v2.5.0（`G4.13`+`G4.18`）、`ai_random_qc_engine.py` v2.3.0 与 `push_turso_hub.py` v1.3.0 强制拦截解析截图、陈旧 PNG、句中剥离及跨题 QID。

