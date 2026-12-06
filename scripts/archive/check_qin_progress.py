import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from turso_writer import _exec

res = _exec("SELECT count(*) as c FROM questions WHERE subject='语文' AND chapter_path LIKE '%沁园春·雪%'")
print("Remaining 沁园春 questions:", res[0]['c'])
