import os
import shutil
import glob
from pathlib import Path

def migrate_media_files(root_dir: str):
    """
    将旧版所有 work_*_scan/papers/*/media/ 的物理图片文件
    全部安全平移至 D:/zy/project/testbatch/output_new/papers/*/media/
    """
    print("[*] 启动全学科旧图片物理搬迁计划...")
    
    # 查找所有旧车间
    legacy_workspaces = glob.glob(os.path.join(root_dir, "work_*_scan"))
    if not legacy_workspaces:
        print("[-] 未找到任何旧版工作区 (work_*_scan)。")
        return
        
    out_new_papers_dir = os.path.join(root_dir, "output_new", "papers")
    os.makedirs(out_new_papers_dir, exist_ok=True)
    
    total_copied = 0
    total_papers = 0
    
    for workspace in legacy_workspaces:
        # 获取该车间下所有的试卷 ID 文件夹
        old_papers_dir = os.path.join(workspace, "papers")
        if not os.path.exists(old_papers_dir):
            continue
            
        for paper_id in os.listdir(old_papers_dir):
            # 过滤掉像 question_bank 这样的非 PID 目录
            if paper_id.startswith("question_bank"):
                continue
                
            old_media_dir = os.path.join(old_papers_dir, paper_id, "media")
            old_media_sol_dir = os.path.join(old_papers_dir, paper_id, "media_sol")
            
            # 确定新版存放路径
            new_media_dir = os.path.join(out_new_papers_dir, paper_id, "media")
            new_media_sol_dir = os.path.join(out_new_papers_dir, paper_id, "media_sol")
            
            copied_for_this_paper = 0
            
            # 搬迁原卷图库
            if os.path.exists(old_media_dir):
                os.makedirs(new_media_dir, exist_ok=True)
                for file_name in os.listdir(old_media_dir):
                    src_file = os.path.join(old_media_dir, file_name)
                    dst_file = os.path.join(new_media_dir, file_name)
                    # 只拷贝文件，跳过像 _watermark_backup 这样的隐藏目录
                    if os.path.isfile(src_file) and not os.path.exists(dst_file):
                        shutil.copy2(src_file, dst_file)
                        copied_for_this_paper += 1
                        
            # 搬迁解析卷图库
            if os.path.exists(old_media_sol_dir):
                os.makedirs(new_media_sol_dir, exist_ok=True)
                for file_name in os.listdir(old_media_sol_dir):
                    src_file = os.path.join(old_media_sol_dir, file_name)
                    dst_file = os.path.join(new_media_sol_dir, file_name)
                    # 只拷贝文件，跳过目录
                    if os.path.isfile(src_file) and not os.path.exists(dst_file):
                        shutil.copy2(src_file, dst_file)
                        copied_for_this_paper += 1
            
            if copied_for_this_paper > 0:
                print(f"  [+] 成功为 {paper_id} 搬迁了 {copied_for_this_paper} 张物理图片。")
                total_papers += 1
                total_copied += copied_for_this_paper

    print(f"\n==============================================")
    print(f"✅ 图片大迁移圆满结束！")
    print(f"✅ 涉及试卷：{total_papers} 套")
    print(f"✅ 安全护送媒体文件总数：{total_copied} 张")
    print(f"✅ 最新据点：D:/zy/project/testbatch/output_new/papers/")
    print(f"==============================================")

if __name__ == "__main__":
    migrate_media_files("D:/zy/project/testbatch")
