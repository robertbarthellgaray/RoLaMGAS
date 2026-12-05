"""Lazy, paginated finite-patch attempt history; recover saved legacy examples."""
from pathlib import Path
import json


def read(folder,offset=0,limit=100):
    if isinstance(offset,bool) or isinstance(limit,bool):raise ValueError('Invalid event-log page')
    try:offset=int(offset);limit=int(limit)
    except (TypeError,ValueError):raise ValueError('Invalid event-log page') from None
    if offset<0 or not 1<=limit<=500:raise ValueError('Invalid event-log page')
    folder=Path(folder)
    def load(name,default):
        try:return json.loads((folder/name).read_text(encoding='utf-8'))
        except (OSError,ValueError):return default
    report=load('report.json',{});records=load('attempts.json',[])
    if not isinstance(report,dict):report={}
    if not isinstance(records,list):records=[]
    full=report.get('attempt_log_coverage')=='complete_finite_attempts'
    if not full:
        # Old beam searches saved the accepted chain and at most twelve failed
        # examples per expansion. Do not pretend they retained every attempt.
        examples=[]
        for branch in report.get('counters',{}).get('branch_diagnostics',[]):examples.extend(branch.get('attempt_examples',[]))
        known={json.dumps(r,sort_keys=True) for r in records if isinstance(r,dict)}
        for r in examples:
            if not isinstance(r,dict):continue
            key=json.dumps(r,sort_keys=True)
            if key not in known:records.append(r);known.add(key)
    records=[r for r in records if isinstance(r,dict) and r.get('body') and r.get('date')]
    total=len(records);latest=list(reversed(records))
    return dict(records=latest[offset:offset+limit],total=total,offset=offset,next_offset=min(total,offset+limit),
        has_more=offset+limit<total,coverage='complete_finite_attempts' if full else 'saved_examples',
        note='Finite-patch and observation attempts; coast-screening states are summarized separately.' if full else 'This older study retained only saved attempt records and examples; some failed attempts were not recorded.')
