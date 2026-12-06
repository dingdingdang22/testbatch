import json

with open('scripts/audit_dependent_questions_report.json', 'r', encoding='utf-8') as f:
    data = json.load(f)

print('Total missing:', len(data['missing_material_cases']))
reading_sub_qs = []
for c in data['missing_material_cases']:
    stem = c['stem']
    # 排除写作、作文题、纯文学文化常识填空、水浒目录
    if any(k in stem for k in ['按要求作文', '自拟题目', '自拟文题', '写一篇文章', '写一篇议论文', '写一篇作文', '文学文化常识填空', '阅读《水浒传》的部分目录']):
        continue
    reading_sub_qs.append(c)

print(f'True reading sub-questions without material: {len(reading_sub_qs)}')
for q in reading_sub_qs:
    print(f"[{q['id']}] [{q['domain']}] {q['stem']}")
