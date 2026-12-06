import os
import json
from glob import glob

def merge_legacy_todos(root_dir: str):
    print("[*] 开始扫描旧系统的任务清单...")
    
    # 查找所有子目录下的 todo_data.json
    legacy_files = glob(os.path.join(root_dir, "work_*_scan", "todo_data.json"))
    if not legacy_files:
        print("[-] 没有找到遗留的任务清单。")
        return
        
    master_todo = []
    
    for file_path in legacy_files:
        subject_name = os.path.basename(os.path.dirname(file_path))
        print(f"  [>] 读取到清单: {subject_name}")
        
        with open(file_path, 'r', encoding='utf-8') as f:
            try:
                data = json.load(f)
            except json.JSONDecodeError:
                continue
                
            orig_root = data.get("root", "")
            
            for item in data.get("todo", []):
                # 将 orig 和 solution_src 转换为绝对路径，避免合并后路径丢失
                if item.get("orig") and not os.path.isabs(item["orig"]):
                    item["orig"] = os.path.join(orig_root, item["orig"]).replace("\\", "/")
                
                if item.get("solution_src") and not os.path.isabs(item["solution_src"]):
                    item["solution_src"] = os.path.join(orig_root, item["solution_src"]).replace("\\", "/")
                    
                # 打上旧车间的来源标记，方便追溯
                item["_legacy_source"] = subject_name
                master_todo.append(item)
                
    master_file = os.path.join(root_dir, "todo_data.json")
    with open(master_file, 'w', encoding='utf-8') as f:
        json.dump({"todo": master_todo}, f, ensure_ascii=False, indent=2)
        
    print(f"\n[+] 完美！成功将 {len(legacy_files)} 个旧清单合并为主清单。")
    print(f"[+] 共有 {len(master_todo)} 份试卷任务被安全迁移至 {master_file}。")
    
    # 顺手生成一个汇总版的 markdown 清单供人阅读
    md_file = os.path.join(root_dir, "全学科统一任务清单.md")
    with open(md_file, 'w', encoding='utf-8') as f:
        f.write("# K12 全学科统一任务清单\n\n")
        f.write("| 试卷ID | 状态 | 学科来源 | 试卷名称 |\n")
        f.write("| --- | --- | --- | --- |\n")
        for item in master_todo:
            # 截取过长的文件名展示
            orig_val = item.get("orig")
            name = os.path.basename(orig_val) if orig_val else "未知试卷"
            f.write(f"| {item.get('id', '')} | {item.get('status', '待处理')} | {item.get('_legacy_source', '')} | {name} |\n")
            
    print(f"[+] 生成了可视化总控面板：{md_file}")

if __name__ == "__main__":
    merge_legacy_todos("D:/zy/project/testbatch")
