import argparse
import sys
import os
import json
import re

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.convert_wmf_to_png import convert_dir
from core.score_cleaner import strip_score_annotations, clean_answer_text, clean_stem

def render_and_check(root_dir: str):
    print("[*] 启动 Phase 3: HTML预览生成与质检")
    
    # 统一指向 output_new 目录
    qbank_dir = os.path.join(root_dir, "output_new", "papers", "question_bank")
    if not os.path.exists(qbank_dir):
        print("[-] 没有找到题库 JSONL 数据。")
        return
        
    print("[1/3] 执行 WMF 图片转换及 HTML 生成...")
    # 先批量转换整个 output_new/papers 下的 wmf
    papers_dir = os.path.join(root_dir, "output_new", "papers")
    if os.path.exists(papers_dir):
        convert_dir(papers_dir, rewrite=True)

    for file in os.listdir(qbank_dir):
        if not file.endswith(".jsonl"):
            continue
            
        pid = file.split("_")[-1].replace(".jsonl", "")
        html_out_dir = os.path.join(root_dir, "output_new", "papers", pid)
        os.makedirs(html_out_dir, exist_ok=True)
        
        # 批量转换 WMF 为 PNG (已在顶层整体执行，这里不再需要单独执行)
        
        html_path = os.path.join(html_out_dir, f"{pid}.html")
        
        # 简单生成排版 HTML 供人工核对
        with open(html_path, 'w', encoding='utf-8') as h_out:
            h_out.write(f"<html><head><meta charset='utf-8'><title>{pid} 预览页</title>")
            h_out.write("""
            <style>
                img { max-width: 100%; height: auto; object-fit: contain; border-radius: 4px; }
                img[src*="media"] { vertical-align: middle; }
                table { border-collapse: collapse; margin: 15px 0; width: 100%; background-color: #fff; }
                th, td { border: 1px solid #999; padding: 8px 12px; text-align: left; font-size: 15px; }
            </style>
            """)
            h_out.write("</head><body style='font-family: sans-serif;'>\n")
            h_out.write(f"<h1>试卷 {pid} 预览</h1>\n")
            
            def fix_img_src(text):
                if not text: return text
                abs_media = f"file:///{html_out_dir.replace(chr(92), '/')}/media/"
                abs_media_sol = f"file:///{html_out_dir.replace(chr(92), '/')}/media_sol/"
                # 把 .wmf 替换为 .png (因为已经被转换了)
                text = re.sub(r'\.wmf', '.png', text, flags=re.IGNORECASE)
                text = re.sub(r'src=["\']media_sol/([^"\']+)["\']', rf'src="{abs_media_sol}\1"', text)
                text = re.sub(r'src=["\']media/([^"\']+)["\']', rf'src="{abs_media}\1"', text)
                return text

            with open(os.path.join(qbank_dir, file), 'r', encoding='utf-8') as f:
                for line in f:
                    q = json.loads(line.strip())
                    q_num = q.get('_provenance', {}).get('number', 0)
                    h_out.write(f"<h3>[{q.get('q_type')}] 第 {q_num or '?'} 题</h3>\n")
                    
                    # 题干
                    stem = fix_img_src(clean_stem(q.get("content", {}).get("stem", "")).replace('\n', '<br>'))
                    h_out.write(f"<p><b>题干：</b> {stem}</p>\n")
                    
                    # 选项
                    options = q.get("content", {}).get("options", [])
                    if options:
                        h_out.write("<div style='margin-left: 20px;'>")
                        for opt in options:
                            h_out.write(f"<div>{fix_img_src(strip_score_annotations(opt).strip())}</div>")
                        h_out.write("</div>")
                        
                    # 解析
                    ans = fix_img_src(clean_answer_text(q.get("solution", {}).get("answer", ""), q_num=q_num).replace('\n', '<br>'))
                    expl = fix_img_src(strip_score_annotations(q.get("solution", {}).get("explanation", "")).strip().replace('\n', '<br>'))
                    h_out.write(f"<p><span style='color:green;'><b>答案：</b> {ans}</span></p>\n")
                    h_out.write(f"<p><span style='color:gray;'><b>解析：</b> {expl}</span></p>\n")
                    h_out.write("<hr>\n")
                    
            h_out.write("</body></html>\n")
        print(f"  [+] 成功生成可视化预览页: {html_path}")
        
    print("[2/3] 执行落库结构化质检（真闸门，非模拟）...")
    # ══ 真闸门：qa_gate 12 道 + 任何阻断项都会汇总到 total_fail ══
    # 历史坑：此处原先是 print("模拟执行…") + print("全部闸门核验绿灯")，
    # 于是无论产物多脏都返回 0，脏数据一路流到 Turso。现改为真实调用，
    # 阻断项非零则整个流水线以退出码 2 中止（对齐旧管线 make_jsonl.py 约定）。
    from core.record_builder import require_gate
    total_fail = 0
    for file in sorted(os.listdir(qbank_dir)):
        if not file.endswith(".jsonl"):
            continue
        subject = file.split("9")[0] if "9" in file else ""
        total_fail += require_gate(os.path.join(qbank_dir, file),
                                   subject=subject, grade="九年级")

    print("[3/3] 汇总质检结论 ...")

    if total_fail:
        print(f"\n  ❌ 质检未通过（{total_fail} 项阻断），已中止。请修复后重跑。")
        return 2
    print("\n  ✅ 质检全通过，产物允许进入 Phase 4 入库。")
    return 0

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="第三阶段：渲染修复与生成HTML预览")
    parser.add_argument("--root", type=str, required=True, help="试卷工作目录")
    args = parser.parse_args()

    raise SystemExit(render_and_check(args.root))
