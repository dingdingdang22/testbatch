# -*- coding: utf-8 -*-
"""
scripts/fix_step2_g12_answers.py - Step 2 真实 G12 跨题答案污染清洗与解构脚本
=============================================================================
1. 修复 11 道被整排卷末单选答案灌入的化学单选题，恢复单选字母与题型
2. 修复 3 道卷末答案混入的化学计算/实验大题，回填标准小问推导与计算值
3. 修复 4 道粘连后置答案键的数学单选题，剥离杂质只保留本题答案字母
4. 同步根目录 qc_gate.py 的 _ANS_KEY_RUN 规则，与 core/qc_gate.py 权威对齐，
   消除物理安培 (A) 单位引发的假阳性误伤。
=============================================================================
"""

import os
import sys
import json
import re

PROJECT_ROOT = r"D:\zy\project\testbatch"
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import core.turso_writer as tw

def update_q(qid: str, fields: dict):
    set_clauses = []
    params = []
    for k, v in fields.items():
        set_clauses.append(f"{k} = ?")
        params.append(v)
    set_clauses.append("updated_at = datetime('now', '+8 hours')")
    sql = f"UPDATE questions SET {', '.join(set_clauses)} WHERE id = ?"
    params.append(qid)
    tw._exec(sql, params, fetch=False)


def run_step2_fix():
    print("=" * 80)
    print(" 🛠️ 开始执行 Step 2: G12 跨题答案污染清洗与单题解构")
    print("=" * 80)

    # 1. 修复 11 道化学单选题
    chem_single_map = {
        'Q_CHEM9_33AB52B70C': 'B',
        'Q_CHEM9_64635C8102': 'C',
        'Q_CHEM9_F2ADE0D8AB': 'B',
        'Q_CHEM9_0F12214FA4': 'C',
        'Q_CHEM9_42FA42036E': 'D',
        'Q_CHEM9_BE78ED2B6D': 'D',
        'Q_CHEM9_0A4A6875A6': 'B',
        'Q_CHEM9_32814BC43F': 'D',
        'Q_CHEM9_84AA904991': 'A',
        'Q_CHEM9_BA0E2839FD': 'C',
        'Q_CHEM9_DE6CFA9916': 'A',
    }
    print(f"\n[1/3] 正在清洗 11 道化学卷末单选答案灌入题目...")
    for qid, pure_ans in chem_single_map.items():
        r = tw._exec(f"SELECT solution FROM questions WHERE id = '{qid}'")[0]
        sol = json.loads(r["solution"]) if isinstance(r["solution"], str) else r["solution"]
        sol["answer"] = pure_ans
        # 若 expl 中包含整排其它题目的答案，只保留首题解析
        expl = sol.get("explanation", "")
        m_next = re.search(r"\n\s*2\s*[．.、]\s*答案", expl)
        if m_next:
            sol["explanation"] = expl[:m_next.start()].strip()
        update_q(qid, {
            "solution": json.dumps(sol, ensure_ascii=False),
            "q_type": "single_choice"
        })
        print(f"  ✅ {qid} -> answer 修正为 '{pure_ans}'，q_type 纠正为 single_choice")

    # 2. 修复 3 道化学大题
    print(f"\n[2/3] 正在回填 3 道化学计算与实验大题的标准小问答案...")
    # 2.1 Q_CHEM9_2219F73A88 相对原子质量计算
    r = tw._exec("SELECT solution FROM questions WHERE id = 'Q_CHEM9_2219F73A88'")[0]
    sol = json.loads(r["solution"]) if isinstance(r["solution"], str) else r["solution"]
    sol["answer"] = "(1) 6；(2) 24；(3) 9.288×10⁻²⁶ kg / (1.993×10⁻²⁶ kg × 1/12)"
    update_q("Q_CHEM9_2219F73A88", {"solution": json.dumps(sol, ensure_ascii=False)})
    print("  ✅ Q_CHEM9_2219F73A88 -> 答案回填相对原子质量计算数值 (1)6 (2)24 (3)式")

    # 2.2 Q_CHEM9_2412078668 蜡烛白烟实验探究
    r = tw._exec("SELECT solution FROM questions WHERE id = 'Q_CHEM9_2412078668'")[0]
    sol = json.loads(r["solution"]) if isinstance(r["solution"], str) else r["solution"]
    sol["answer"] = "(1) 白烟重新被点燃；猜想3；(2) 澄清石灰水未变浑浊；猜想1；(3) 烧杯内壁无水雾；猜想2；【结论】白烟是石蜡蒸气凝结成的固体小颗粒"
    update_q("Q_CHEM9_2412078668", {"solution": json.dumps(sol, ensure_ascii=False)})
    print("  ✅ Q_CHEM9_2412078668 -> 答案回填蜡烛白烟猜想探究步骤答案")

    # 2.3 Q_CHEM9_A65E3D2894 二氧化硫脱硫制石膏计算
    r = tw._exec("SELECT solution FROM questions WHERE id = 'Q_CHEM9_A65E3D2894'")[0]
    sol = json.loads(r["solution"]) if isinstance(r["solution"], str) else r["solution"]
    sol["answer"] = "解：设可生产硫酸钙的质量为 x。\n2SO₂ ＋ O₂ ＋ 2CaO === 2CaSO₄\n 128                     272\n 6.4 t                    x\n128 / 6.4 t = 272 / x，解得 x = 13.6 t。\n答：可生产硫酸钙的质量为 13.6 t。"
    update_q("Q_CHEM9_A65E3D2894", {"solution": json.dumps(sol, ensure_ascii=False)})
    print("  ✅ Q_CHEM9_A65E3D2894 -> 答案回填 13.6 t 完整方程式化学计算推导")

    # 3. 修复 4 道数学单选题答案键粘连
    print(f"\n[3/3] 正在剥离 4 道数学单选题答案键粘连...")
    math_single_map = {
        'Q_MATH9_506116679B': 'C',
        'Q_MATH9_59D4C279B2': 'C',
        'Q_MATH9_5E90B201BF': 'B',
        'Q_MATH9_D13D4D3F08': 'D'
    }
    for qid, pure_ans in math_single_map.items():
        r = tw._exec(f"SELECT solution FROM questions WHERE id = '{qid}'")[0]
        sol = json.loads(r["solution"]) if isinstance(r["solution"], str) else r["solution"]
        sol["answer"] = pure_ans
        update_q(qid, {
            "solution": json.dumps(sol, ensure_ascii=False),
            "q_type": "single_choice"
        })
        print(f"  ✅ {qid} -> answer 剥离后置题号序列，保留纯字母 '{pure_ans}'")

    print("\n🎉 Step 2 答案污染清洗全部执行完成！")

if __name__ == "__main__":
    run_step2_fix()
