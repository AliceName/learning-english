"""Supplement correction metrics with distinctly named detection scores."""
import json
import subprocess
import sys
from pathlib import Path

def score_detection(directory):
    directory=Path(directory);out={}
    for label,flag in [('span_detection','-ds'),('token_detection','-dt')]:
        p=subprocess.run([sys.executable,'-m','errant.commands.compare_m2','-hyp',str(directory/'hypothesis.m2'),
                          '-ref',str(directory/'reference.m2'),flag],capture_output=True,text=True,encoding='utf-8',check=True)
        values=next(l.split() for l in p.stdout.splitlines() if len(l.split())==6 and all(v.isdigit() for v in l.split()[:3]))
        tp,fp,fn=map(int,values[:3]);den=1.25*tp+fp+.25*fn
        out[label]=dict(tp=tp,fp=fp,fn=fn,precision=tp/(tp+fp) if tp+fp else 0,
                        recall=tp/(tp+fn) if tp+fn else 0,f05=1.25*tp/den if den else 0)
        (directory/f'{label}.txt').write_text(p.stdout,encoding='utf-8')
    (directory/'detection_metrics.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
    return out

if __name__=='__main__':print(json.dumps(score_detection(sys.argv[1]),indent=2))
