import json

def fix_p172_ghost_images():
    file_path = "D:/zy/project/testbatch/output_new/物理_turso_ready.jsonl"
    
    with open(file_path, 'r', encoding='utf-8') as f:
        lines = f.readlines()
        
    for i, line in enumerate(lines):
        if not line.strip(): continue
        q = json.loads(line)
        
        # 定位 P172
        if q.get("_provenance", {}).get("paper") == "P172":
            
            # 清理第 2 题的幽灵碎图
            if q["_provenance"]["number"] == 2:
                # 剔除所有 <img class="qfig" src="media/image...png" alt="题图">
                # 保留纯净的题干
                import re
                clean_stem = re.sub(r'<img[^>]+src="media/image(?:8|9|10|11|12|13|14|15|16)\.png"[^>]*>', '', q["content"]["stem"])
                q["content"]["stem"] = clean_stem.strip()
                lines[i] = json.dumps(q, ensure_ascii=False) + "\n"
                
            # 补全第 3 题确实的文字
            if q["_provenance"]["number"] == 3:
                stem = q["content"]["stem"]
                # 替换“灯和灯均发光” -> “灯L₁和灯L₂均发光”
                stem = stem.replace("灯和灯均发光", "灯L₁和灯L₂均发光")
                q["content"]["stem"] = stem
                lines[i] = json.dumps(q, ensure_ascii=False) + "\n"
                
    # 写回文件
    with open(file_path, 'w', encoding='utf-8') as f:
        f.writelines(lines)
        
    print("[+] P172 第2题的碎图已清空，第3题缺失文本已补齐！")

if __name__ == "__main__":
    fix_p172_ghost_images()
