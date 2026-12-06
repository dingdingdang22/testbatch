import os
import sys
import json
import re

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.score_cleaner import strip_score_annotations, clean_answer_text

def generate_specific_html(target_pids, src_dir, out_dir):
    print(f"[*] 正在从 {src_dir} 扫描并提取特定试卷的数据...")
    
    os.makedirs(out_dir, exist_ok=True)
    
    papers_data = {pid: [] for pid in target_pids}
    
    search_dirs = [src_dir]
    qb = os.path.join(src_dir, "papers", "question_bank")
    if os.path.isdir(qb):
        search_dirs.append(qb)

    for scan_dir in search_dirs:
      for filename in os.listdir(scan_dir):
        if not filename.endswith(".jsonl"):
            continue
        # ★ 必须排除汇总类文件：汇总里已含各单卷，重复累加会让同一卷题数翻倍
        # （数学 M002 曾渲染出 60 题 = 30×2，migrate_runner 侧已踩过同一个坑）
        if any(k in filename for k in ("全量汇总", "turso_ready", "汇总")):
            continue

        file_path = os.path.join(scan_dir, filename)
        fname_pid = next((pid for pid in target_pids if pid in filename), None)
        with open(file_path, 'r', encoding='utf-8') as f:
            for line in f:
                if not line.strip():
                    continue
                q = json.loads(line)
                pid = q.get("_provenance", {}).get("paper") or fname_pid
                
                if pid in papers_data:
                    papers_data[pid].append(q)

    # 确定学科与对应旧工作区的映射
    subject_to_workspace = {
        "英语": "work_eng9_scan",
        "数学": "work_math9_scan",
        "化学": "work_chem9_scan",
        "语文": "work_chn9_scan",
        "物理": "work_phys9_scan"
    }

    # 执行 WMF 转 PNG (很重要，因为新引擎提取的 OMML/OLE 图片是 .wmf)
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        from core.convert_wmf_to_png import convert_dir
        # 遍历所有生成的 html 所在试卷目录的 media 文件夹进行转换
        for pid in papers_data.keys():
            pid_media_dir = os.path.join(out_dir, "papers", pid, "media")
            if os.path.exists(pid_media_dir):
                convert_dir(pid_media_dir)
            pid_media_sol_dir = os.path.join(out_dir, "papers", pid, "media_sol")
            if os.path.exists(pid_media_sol_dir):
                convert_dir(pid_media_sol_dir)
    except Exception as e:
        print(f"[-] WMF 转 PNG 失败: {e}")

    def fix_image_src(text, pid, subject):
        if not text:
            return text
        
        # 将 .wmf 的引用强制替换为 .png，因为上面已经转换了
        text = re.sub(r'\.wmf', '.png', text, flags=re.IGNORECASE)
        
        workspace = subject_to_workspace.get(subject, "")
        
        # 相对路径：预览面板会拦截 file:/// 本地盘链接，公式图会整卷裂开。
        # HTML 在 preview_html/，配图复制到 preview_html/media_<pid>/。
        rel_media = f"media_{pid}/"
        rel_media_sol = f"media_sol_{pid}/"

        text = re.sub(r'src=["\']media_sol/([^"\']+)["\']', rf'src="{rel_media_sol}\1"', text)
        text = re.sub(r'src=["\']media/([^"\']+)["\']', rf'src="{rel_media}\1"', text)
        
        return text

    generated_htmls = []
    
    for pid, questions in papers_data.items():
        if not questions:
            print(f"  [-] 未找到试卷 {pid} 的数据。")
            continue
            
        questions.sort(key=lambda x: x.get("_provenance", {}).get("number", 0))

        import shutil
        papers_root = os.path.join(src_dir, "papers", pid)
        for src_name, dst_name in (("media", f"media_{pid}"), ("media_sol", f"media_sol_{pid}")):
            src_media = os.path.join(papers_root, src_name)
            dst_media = os.path.join(out_dir, dst_name)
            if os.path.isdir(src_media):
                os.makedirs(dst_media, exist_ok=True)
                for fn in os.listdir(src_media):
                    if fn.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".svg")):
                        shutil.copy2(os.path.join(src_media, fn), os.path.join(dst_media, fn))

        html_path = os.path.join(out_dir, f"{pid}_preview.html")
        with open(html_path, 'w', encoding='utf-8') as h_out:
            h_out.write(f"<html><head><meta charset='utf-8'><title>{pid} 终极预览</title>")
            
            # 注入全局 CSS 样式
            h_out.write("""
            <style>
                /* 全局图片防爆宽机制：锁定最大宽度为 100%，高度自适应，防止图片撑破排版 */
                img {
                    max-width: 100%;
                    height: auto;
                    object-fit: contain;
                    border-radius: 4px;
                }
                
                /* 处理内联公式/文字图片的垂直居中对齐 */
                img[src*="media"] {
                    vertical-align: middle;
                }
                
                /* 全局表格边框重排：实现清晰的合并边框线，增加内边距 */
                table {
                    border-collapse: collapse;
                    margin: 15px 0;
                    width: 100%;
                    background-color: #fff;
                }
                th, td {
                    border: 1px solid #999;
                    padding: 8px 12px;
                    text-align: left;
                    font-size: 15px;
                }
                th {
                    background-color: #f5f5f5;
                }
            </style>
            """)
            
            h_out.write("</head>")
            h_out.write("<body style='font-family: Arial, sans-serif; line-height: 1.6; max-width: 900px; margin: 0 auto; padding: 20px; background-color: #fafafa;'>\n")
            h_out.write(f"<h1 style='text-align: center; border-bottom: 2px solid #ccc; padding-bottom: 10px; color: #333;'>试卷 {pid} 数据清洗验证预览</h1>\n")
            
            for q in questions:
                q_type = q.get("q_type", "未知题型")
                q_num = q.get("_provenance", {}).get("number", "?")
                subject = q.get("subject", "")
                
                h_out.write(f"<div style='border: 1px solid #eee; border-radius: 8px; padding: 15px; margin-bottom: 20px; box-shadow: 2px 2px 8px rgba(0,0,0,0.05);'>")
                h_out.write(f"<h3><span style='background: #eef; padding: 3px 8px; border-radius: 4px; font-size: 14px;'>{subject}</span> [{q_type}] 第 {q_num} 题</h3>\n")
                
                stem = strip_score_annotations(q.get("content", {}).get("stem", "")).strip().replace('\n', '<br>')
                stem = fix_image_src(stem, pid, subject)
                h_out.write(f"<p style='font-size: 16px;'><b>题干：</b><br>{stem}</p>\n")
                
                options = q.get("content", {}).get("options", [])
                if options:
                    h_out.write("<div style='margin-left: 20px; color: #333;'>")
                    for opt in options:
                        opt_html = fix_image_src(strip_score_annotations(opt).strip(), pid, subject)
                        h_out.write(f"<div>{opt_html}</div>")
                    h_out.write("</div>")
                
                ans = clean_answer_text(q.get("solution", {}).get("answer", ""), q_num=q_num if isinstance(q_num, int) else 0).replace('\n', '<br>')
                ans = fix_image_src(ans, pid, subject)
                
                expl = strip_score_annotations(q.get("solution", {}).get("explanation", "")).strip().replace('\n', '<br>')
                expl = fix_image_src(expl, pid, subject)
                
                h_out.write(f"<div style='margin-top: 15px; padding: 10px; background-color: #f9fdf9; border-left: 4px solid #4caf50;'>")
                h_out.write(f"<p><span style='color:#2e7d32;'><b>[清洗后答案]</b></span><br>{ans}</p>\n")
                h_out.write(f"<p><span style='color:#555;'><b>[清洗后解析]</b></span><br>{expl}</p>\n")
                h_out.write("</div>")
                h_out.write("</div>\n")
                
            h_out.write("</body></html>\n")
            
        print(f"  [+] 成功生成带有正确图片的预览页: {html_path} (共 {len(questions)} 题)")
        generated_htmls.append(html_path)
        
    return generated_htmls

if __name__ == "__main__":
    targets = ["C001", "C002", "CH006", "CH007", "E001", "E002", "M001", "M011", "P164", "P172"]
    src_directory = "D:/zy/project/testbatch/output_new"
    out_directory = "D:/zy/project/testbatch/preview_html"
    generate_specific_html(targets, src_directory, out_directory)