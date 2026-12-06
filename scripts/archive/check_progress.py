import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from turso_writer import _exec

res = _exec("SELECT count(*) as c FROM questions WHERE content LIKE '%compound%'")
print("Compound count:", res[0]['c'])

c_chn = _exec("SELECT count(*) as c FROM questions WHERE subject='语文' AND content LIKE '%compound%'")
print("CHN compound:", c_chn[0]['c'])

c_eng = _exec("SELECT count(*) as c FROM questions WHERE subject='英语' AND content LIKE '%compound%'")
print("ENG compound:", c_eng[0]['c'])
