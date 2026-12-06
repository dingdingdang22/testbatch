# -*- coding: utf-8 -*-
"""
更新 C070 JSONL 并生成可交互预览的 HTML 文件
包含完整的题目、选项、答案、解析以及本地配图
"""
import os
import sys
import json
import re
import html
import shutil

sys.path.insert(0, r"D:\zy\project\testbatch")
from core.score_cleaner import strip_score_annotations

C070_DIR = r"D:\zy\project\testbatch\hub\repository\化学\papers\C070"
JSONL_PATH = os.path.join(C070_DIR, "化学9年级_C070.jsonl")
PREVIEW_DIR = r"D:\zy\project\testbatch\preview_html"

def update_jsonl_and_generate_html():
    with open(JSONL_PATH, "r", encoding="utf-8") as f:
        questions = [json.loads(line) for line in f if line.strip()]

    print(f"[*] 读取到 {len(questions)} 道题目")

    # 1. 修正 Q13, Q14, Q15, Q16, Q17 答案与解析
    # Q13 (index 12)
    questions[12]["solution"]["answer"] = "(1)①D　②B　③A　④F　⑤G　⑥C\n(2)转动或上下移动试管刷\n(3)增大受热面积，有利于液体回流"
    
    # Q14 (index 13)
    questions[13]["solution"]["answer"] = "(1)铁架台；量筒\n(2)12.4 g；7.6 g\n(3)试管炸裂\n(4)50 mL的量筒和胶头滴管；小于"
    
    # Q15 (index 14) - 补全缺失的《浪淘沙》阅读短文，并补充完整解析
    questions[14]["content"]["stem"] = """(12分)阅读下面的短文，回答问题。
《浪淘沙》(刘禹锡)：“日照澄洲江雾开，淘金女伴满江隈。美人首饰侯王印，尽是沙中浪底来。”沙里淘金是一种古老的采金方法。金，柔软金黄，熔点约1 067 ℃，稳定性强，不易被氧化，历来是财富的象征。但金在地壳中含量极低，沙里淘金异常艰苦，且收获甚微。
(1)以上叙述中，属于金的物理性质的是__________________________________，属于金的化学性质的是________________________。
(2)“沙里淘金”利用的是金和沙的________不同，属于物质的________(填“物理”或“化学”)性质。
(3)“沙里淘金”这一变化过程属于________(填“物理”或“化学”)变化。
(4)由短文可知，金的一种用途是________。"""
    questions[14]["solution"]["answer"] = "(1)柔软金黄，熔点约1 067 ℃；稳定性强，不易被氧化\n(2)密度；物理\n(3)物理\n(4)作首饰"
    questions[14]["solution"]["explanation"] = """【分析】
(1) 物质不需要发生化学变化就表现出来的性质叫物理性质，如颜色、状态、硬度、熔点、密度等，故短文中属于金的物理性质的是“柔软金黄，熔点约1 067 ℃”；物质在化学变化中表现出来的性质叫化学性质，故属于金的化学性质的是“稳定性强，不易被氧化”。
(2) “沙里淘金”是用水冲洗含金的沙子，由于金的密度远大于沙子的密度，沙子被水冲走而金颗粒留下来，利用的是金和沙的密度不同；密度不需要通过化学变化表现出来，属于物理性质。
(3) “沙里淘金”过程中只是将金与泥沙分离，没有新物质生成，属于物理变化。
(4) 由诗句“美人首饰侯王印，尽是沙中浪底来”可知，金可以用来制作首饰（或制作印章等）。"""

    # Q16 (index 15) - 同步修复被 MATERIAL_LINE 误吞的导语与【猜想与假设】及表格位置
    questions[15]["content"]["stem"] = """(24分)探究液化气燃烧的变化。
小刚同学在帮妈妈做饭时观察到液化气燃烧的现象，他认为液化气燃烧应属于化学变化。小刚在妈妈的帮助下对此展开了探究。请你参与他的探究过程并回答有关问题。
【提出问题】液化气燃烧是化学变化吗？
【查阅资料】液化气是混合物，主要含碳、氢两种元素。
【猜想与假设】假设是利用已有的知识和经验进行加工处理形成的一种能被检验的假设性结论，其表述方式为“如果……那么……”。
(1)对于液化气燃烧是否为化学变化，你的假设是：如果______________________________________，那么是化学变化。
【收集证据】小刚设计了下列实验来验证自己的猜想与假设。
(2)打开液化气，并将其调至最小火，把一只干冷的玻璃杯罩在火焰上。
①观察到玻璃杯内壁出现________。
②小心地用手摸玻璃杯外壁，有________感觉。
③将玻璃杯迅速倒置，向其中加入少量澄清石灰水，振荡。观察到________________________________________________________________________。
(3)分析：液化气燃烧产生的新物质是________________。
【获得结论】
(4)液化气燃烧为__________________。
【反思与交流】
(5)液化气燃烧过程伴随着发光、放热的现象，小刚认为有发光、放热现象的变化不一定是化学变化。你认为小刚的观点是否正确：________(填“正确”或“不正确”)。试举一例说明：______________。
【改进实验】探究液化气燃烧的产物。
【查阅资料】硫酸铜是一种白色粉末，具有吸水性，吸水后变为蓝色。
【进行实验】如表所示
| 实验步骤 | 实验现象 | 实验结论 |
| --- | --- | --- |
| 在两个表面皿中分别加入硫酸铜粉末和澄清石灰水，用烧杯罩在液化气火焰和表面皿上方 | __________ | 液化气燃烧的产物有二氧化碳和水 |
(6)①补全上表中的实验现象：______________________________________。
②该实验中，硫酸铜粉末的作用是__________________。改进实验的优点是__________________。"""
    questions[15]["solution"]["answer"] = "(1)液化气燃烧生成了新物质\n(2)①水雾　②发烫　③澄清石灰水变浑浊\n(3)水、二氧化碳\n(4)化学变化\n(5)正确；电灯通电发光、放热(合理即可)\n(6)①硫酸铜粉末变蓝，澄清石灰水变浑浊　②检验是否有水生成；能同时检验两种产物"
    questions[15]["solution"]["explanation"] = """【分析】液化气燃烧生成了水和二氧化碳，生成了新物质，属于化学变化。
(1) 化学变化是有新物质生成的变化。假设：如果液化气燃烧生成了新物质，那么是化学变化。
(2) ①把一只干冷的玻璃杯罩在火焰上方，水蒸气遇冷凝结成小水珠，观察到玻璃杯内壁出现水雾；②小心地用手摸玻璃杯外壁，有发烫的感觉，说明燃烧放热；③向玻璃杯中加入少量澄清石灰水，振荡，二氧化碳能使澄清石灰水变浑浊，观察到澄清石灰水变浑浊。
(3) 液化气燃烧产生的新物质是水和二氧化碳。
(4) 【获得结论】液化气燃烧生成了新物质，为化学变化。
(5) 【反思与交流】小刚的观点正确。例如：电灯通电发光、放热，没有新物质生成，属于物理变化，因此有发光、放热现象的变化不一定是化学变化。
(6) 【改进实验】①无水硫酸铜是白色粉末，吸水后变蓝，二氧化碳能使澄清石灰水变浑浊，故实验现象为：硫酸铜粉末变蓝，澄清石灰水变浑浊；②无水硫酸铜粉末的作用是检验是否有水生成；改进实验的优点是能同时检验两种产物。"""

    # Q17 (index 16)
    questions[16]["solution"]["answer"] = "(1)1\n(2)水雾\n(3)3；石蜡具有可燃性，而二氧化碳和水蒸气都不具有可燃性\n(4)无法判断使澄清石灰水变浑浊的二氧化碳是原来蜡烛燃烧产生的还是蜡烛熄灭时产生的\n(5)固态\n(6)物理\n(7)CD"
    questions[16]["solution"]["explanation"] = """【分析】
(1) 实验1：吹灭蜡烛，立即用内壁涂有澄清石灰水的烧杯罩住白烟，观察到澄清石灰水变浑浊，二氧化碳能使澄清石灰水变浑浊，得出结论：猜想1成立。
(2) 实验2：用干冷的烧杯罩住白烟，烧杯内没有出现水雾，而是出现了一些白色固体物质，说明白烟不是水蒸气，得出结论：猜想2不成立。
(3) 实验3：用火柴去点燃白烟，蜡烛重新被点燃，说明白烟具有可燃性，这为猜想3提供了证据；同时可证明其他猜想不成立，原因是石蜡具有可燃性，而二氧化碳和水蒸气都不具有可燃性。
(4) 【反思与评价】实验1结论不正确，原因是：无法判断使澄清石灰水变浑浊的二氧化碳是原来蜡烛燃烧产生的还是蜡烛熄灭时产生的。
(5) 烟是由固体小颗粒悬浮在空气中形成的，雾是由小液滴形成的，故烟的状态为固态，不可能是二氧化碳和水蒸气。
(6) 蜡烛熄灭后产生白烟是石蜡蒸气遇冷凝华成石蜡固体小颗粒的过程，没有新物质生成，属于物理变化。
(7) 【拓展提升】
A. 蜡烛燃烧前密闭容器内的气体是空气，并非全部是氧气，说法错误；
B. 由图象可知，氧气的体积分数下降到约16%时蜡烛熄灭，氧气并未全部被消耗，说法错误；
C. 容器内原本就含有氮气、稀有气体等，蜡烛熄灭后容器内的气体并不全部是二氧化碳，说法正确；
D. 蜡烛熄灭的原因是容器内氧气的体积分数小于一定值时蜡烛无法继续燃烧，说法正确。
故选CD。"""

    # 1.5 全卷统一移除分值标注（如 "(10分)"、"(12分)"、"(24分)"、"(18分)" 等）
    for q in questions:
        c = q.get("content", {})
        s = q.get("solution", {})
        if c.get("stem"):
            c["stem"] = strip_score_annotations(c["stem"]).strip()
        if c.get("options"):
            c["options"] = [strip_score_annotations(o).strip() for o in c["options"]]
        if s.get("explanation"):
            s["explanation"] = strip_score_annotations(s["explanation"]).strip()
        if s.get("answer"):
            s["answer"] = strip_score_annotations(s["answer"]).strip()

    # 2. 回写更新后的 JSONL 文件
    with open(JSONL_PATH, "w", encoding="utf-8") as f:
        for q in questions:
            f.write(json.dumps(q, ensure_ascii=False) + "\n")
    print(f"[+] JSONL 文件已成功更新: {JSONL_PATH}")

    # 3. 准备 HTML 预览生成
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    
    # 复制媒体文件到 preview_html/media_C070 和 preview_html/media_sol_C070
    dst_media = os.path.join(PREVIEW_DIR, "media_C070")
    dst_media_sol = os.path.join(PREVIEW_DIR, "media_sol_C070")
    os.makedirs(dst_media, exist_ok=True)
    os.makedirs(dst_media_sol, exist_ok=True)

    src_media = os.path.join(C070_DIR, "media")
    src_media_sol = os.path.join(C070_DIR, "media_sol")

    if os.path.exists(src_media):
        for f in os.listdir(src_media):
            shutil.copy2(os.path.join(src_media, f), os.path.join(dst_media, f))
    if os.path.exists(src_media_sol):
        for f in os.listdir(src_media_sol):
            shutil.copy2(os.path.join(src_media_sol, f), os.path.join(dst_media_sol, f))
    print("[+] 预览所需媒体资源已同步复制到位")

    def fix_preview_img(text):
        if not text:
            return ""
        # 替换图片路径为相对 preview_html 的路径
        t = re.sub(r'src=["\']media_sol/([^"\']+)["\']', r'src="media_sol_C070/\1"', text)
        t = re.sub(r'src=["\']media/([^"\']+)["\']', r'src="media_C070/\1"', t)
        return t

    # 4. 生成统一美观的 HTML 页面
    preview_html_path = os.path.join(PREVIEW_DIR, "C070_preview.html")
    repo_html_path = os.path.join(C070_DIR, "C070.html")

    html_content = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>化学九年级 C070 试卷预览（含最新修正答案）</title>
<style>
    body {{
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
        line-height: 1.6;
        color: #1e293b;
        background-color: #f8fafc;
        margin: 0;
        padding: 24px;
    }}
    .container {{
        max-width: 960px;
        margin: 0 auto;
        background: #ffffff;
        border-radius: 12px;
        box-shadow: 0 4px 16px rgba(0,0,0,0.06);
        padding: 32px 40px;
    }}
    header {{
        text-align: center;
        border-bottom: 2px solid #e2e8f0;
        padding-bottom: 20px;
        margin-bottom: 28px;
    }}
    h1 {{
        font-size: 26px;
        color: #0f172a;
        margin: 0 0 10px 0;
    }}
    .meta-bar {{
        display: flex;
        justify-content: center;
        gap: 16px;
        font-size: 14px;
        color: #64748b;
    }}
    .tag {{
        background: #e0f2fe;
        color: #0369a1;
        padding: 3px 10px;
        border-radius: 9999px;
        font-weight: 500;
    }}
    .qcard {{
        border: 1px solid #e2e8f0;
        border-radius: 10px;
        padding: 20px 24px;
        margin-bottom: 24px;
        background: #ffffff;
        transition: box-shadow 0.2s ease;
    }}
    .qcard:hover {{
        box-shadow: 0 4px 12px rgba(0,0,0,0.05);
    }}
    .qcard.highlight {{
        border: 2px solid #10b981;
        background: #f0fdf4;
    }}
    .qhead {{
        display: flex;
        align-items: center;
        justify-content: space-between;
        margin-bottom: 14px;
        border-bottom: 1px dashed #e2e8f0;
        padding-bottom: 8px;
    }}
    .qnum-badge {{
        font-size: 16px;
        font-weight: 700;
        color: #1e293b;
    }}
    .qtype-badge {{
        font-size: 12px;
        background: #f1f5f9;
        color: #475569;
        padding: 2px 8px;
        border-radius: 4px;
        margin-left: 8px;
    }}
    .fix-badge {{
        font-size: 12px;
        background: #10b981;
        color: #ffffff;
        padding: 2px 8px;
        border-radius: 4px;
        margin-left: 8px;
        font-weight: 600;
    }}
    .diff-badge {{
        font-size: 12px;
        padding: 2px 8px;
        border-radius: 4px;
        font-weight: 600;
    }}
    .diff-易 {{ background: #dcfce7; color: #15803d; }}
    .diff-较易 {{ background: #e0f2fe; color: #0369a1; }}
    .diff-中 {{ background: #fef3c7; color: #b45309; }}
    .diff-难 {{ background: #fee2e2; color: #b91c1c; }}
    .qstem {{
        font-size: 15px;
        font-weight: 500;
        margin-bottom: 14px;
        color: #1e293b;
    }}
    .opts-grid {{
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
        gap: 10px;
        margin-bottom: 14px;
    }}
    .opt-item {{
        background: #f8fafc;
        border: 1px solid #cbd5e1;
        border-radius: 6px;
        padding: 8px 12px;
        font-size: 14px;
    }}
    .ans-box {{
        background: #f8fafc;
        border-left: 4px solid #10b981;
        border-radius: 0 6px 6px 0;
        padding: 12px 16px;
        margin-top: 14px;
    }}
    .ans-title {{
        font-weight: 700;
        color: #065f46;
        font-size: 14px;
        margin-bottom: 4px;
    }}
    .ans-val {{
        color: #047857;
        font-size: 15px;
        font-weight: 600;
        white-space: pre-wrap;
    }}
    .expl-box {{
        background: #f8fafc;
        border-left: 4px solid #3b82f6;
        border-radius: 0 6px 6px 0;
        padding: 12px 16px;
        margin-top: 10px;
    }}
    .expl-title {{
        font-weight: 700;
        color: #1e40af;
        font-size: 14px;
        margin-bottom: 4px;
    }}
    .expl-val {{
        color: #334155;
        font-size: 14px;
        white-space: pre-wrap;
    }}
    img {{
        max-width: 100%;
        height: auto;
        vertical-align: middle;
        border-radius: 4px;
    }}
    table {{
        border-collapse: collapse;
        width: 100%;
        margin: 12px 0;
        font-size: 14px;
    }}
    th, td {{
        border: 1px solid #cbd5e1;
        padding: 8px 12px;
        text-align: left;
    }}
    th {{
        background-color: #f1f5f9;
    }}
</style>
</head>
<body>
<div class="container">
    <header>
        <h1>人教版九年级化学上册 · 第一单元 综合素质评价 (C070)</h1>
        <div class="meta-bar">
            <span class="tag">试卷编号: C070</span>
            <span class="tag">总题数: 17 题</span>
            <span class="tag">满分: 100 分</span>
            <span class="tag">状态: 已全量清除题目分值标注 & 完成 Q15/Q16/Q17 修复校验</span>
        </div>
    </header>
"""

    def md_table_to_html(text):
        lines = text.split("\n")
        out_lines = []
        in_tbl = False
        tbl_rows = []
        for line in lines:
            if line.strip().startswith("|") and line.strip().endswith("|"):
                if re.match(r"^\|\s*---", line.strip()):
                    continue
                cells = [c.strip() for c in line.strip()[1:-1].split("|")]
                if not in_tbl:
                    in_tbl = True
                    tbl_rows.append("<tr>" + "".join(f"<th>{c}</th>" for c in cells) + "</tr>")
                else:
                    tbl_rows.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
            else:
                if in_tbl:
                    out_lines.append("<table>" + "".join(tbl_rows) + "</table>")
                    tbl_rows = []
                    in_tbl = False
                out_lines.append(line)
        if in_tbl:
            out_lines.append("<table>" + "".join(tbl_rows) + "</table>")
        return "<br>".join(out_lines)

    for i, q in enumerate(questions):
        qnum = q.get("_provenance", {}).get("number", i + 1)
        qtype = q.get("q_type", "未知题型")
        diff = q.get("difficulty", "中")
        stem = md_table_to_html(fix_preview_img(q.get("content", {}).get("stem", "")))
        options = q.get("content", {}).get("options", [])
        ans = fix_preview_img(q.get("solution", {}).get("answer", "")).replace("\n", "<br>")
        expl = fix_preview_img(q.get("solution", {}).get("explanation", "")).replace("\n", "<br>")
        
        is_fixed = qnum in (15, 16, 17)
        card_class = "qcard highlight" if is_fixed else "qcard"
        fix_tag = '<span class="fix-badge">重点核验修复题</span>' if is_fixed else ""

        html_content += f"""
    <div class="{card_class}" id="q{qnum}">
        <div class="qhead">
            <div>
                <span class="qnum-badge">第 {qnum} 题</span>
                <span class="qtype-badge">{qtype}</span>
                {fix_tag}
            </div>
            <span class="diff-badge diff-{diff}">难度: {diff}</span>
        </div>
        <div class="qstem">{stem}</div>
"""
        if options:
            html_content += '<div class="opts-grid">'
            for opt in options:
                opt_html = fix_preview_img(opt)
                html_content += f'<div class="opt-item">{opt_html}</div>'
            html_content += '</div>'

        html_content += f"""
        <div class="ans-box">
            <div class="ans-title">【标准正确答案】</div>
            <div class="ans-val">{ans}</div>
        </div>
        <div class="expl-box">
            <div class="expl-title">【试题详尽解析】</div>
            <div class="expl-val">{expl}</div>
        </div>
    </div>
"""

    html_content += """
</div>
</body>
</html>
"""

    # 写入预览目录 HTML
    with open(preview_html_path, "w", encoding="utf-8") as f:
        f.write(html_content)
    print(f"[+] 独立预览页面已生成: {preview_html_path}")

    # 同时在 repository 目录下写一份，使用绝对/相对路径适配
    def fix_repo_img(text):
        if not text:
            return ""
        t = re.sub(r'src="media_sol_C070/([^"]+)"', r'src="media_sol/\1"', text)
        t = re.sub(r'src="media_C070/([^"]+)"', r'src="media/\1"', t)
        return t

    repo_html = fix_repo_img(html_content)
    with open(repo_html_path, "w", encoding="utf-8") as f:
        f.write(repo_html)
    print(f"[+] 题库归档 HTML 已同步更新: {repo_html_path}")

    return preview_html_path, repo_html_path

if __name__ == "__main__":
    update_jsonl_and_generate_html()
