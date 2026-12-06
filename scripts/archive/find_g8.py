with open('qc_gate.py', 'r', encoding='utf-8') as f:
    text = f.read()

idx = 0
while True:
    pos = text.find('rep.hit("G8"', idx)
    if pos == -1:
        break
    print("--- HIT G8 at", pos, "---")
    print(text[max(0, pos-200):min(len(text), pos+300)])
    idx = pos + 1
