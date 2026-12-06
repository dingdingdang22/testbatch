with open('qc_gate.py', 'r', encoding='utf-8') as f:
    text = f.read()

pos = text.find('G8.2 题干题源标签污染拦截')
if pos != -1:
    print(text[pos:pos+2000])
