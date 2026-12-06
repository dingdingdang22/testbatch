with open('scripts/chinese_pipeline_runner.py', 'r', encoding='utf-8') as f:
    text = f.read()

pos = text.find('comp_stem = f"阅读下面的选文')
if pos != -1:
    print(text[pos-400:pos+300])
