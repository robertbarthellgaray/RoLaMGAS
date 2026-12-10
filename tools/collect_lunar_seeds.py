"""Harvest passing finite lunar solutions, optionally after a running search ends."""
import argparse,json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from lunar_seed_library import collect
from ephemeris import atomic_json


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',type=Path,required=True);p.add_argument('--library',type=Path,required=True)
    p.add_argument('--wait',action='store_true');p.add_argument('--receipt',type=Path);args=p.parse_args()
    deadline=time.monotonic()+12*3600
    while True:
        try:
            receipt=collect(args.run,args.library)
            status=json.loads((args.run/'gui_status.json').read_text(encoding='utf-8'))
        except (PermissionError,json.JSONDecodeError):
            if time.monotonic()>deadline:raise
            time.sleep(2);continue
        receipt.update(search_state=status.get('state'),checked_unix=time.time())
        if args.receipt:atomic_json(args.receipt,receipt)
        print(json.dumps(receipt),flush=True)
        if not args.wait or status.get('state') in ('finished','failed','stopped'):break
        if time.monotonic()>deadline:raise TimeoutError('Collector timed out; collected seeds remain saved')
        time.sleep(15)
