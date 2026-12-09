"""Small resumable Horizons downloads, isolated by coordinate center."""
from pathlib import Path
import math,time,os,json
from contextlib import contextmanager
from http.client import IncompleteRead
from ephemeris import Ephemerides,fetch,JD0,calendar,BODIES,identity,cache_stem


def missing_ranges(folder,body,start,end,step,center_id):
    """Subtract compatible on-disk coverage before choosing download chunks."""
    intervals=[];current=identity(body)
    for path in Path(folder).glob(cache_stem(body)+'_*.json'):
        try:
            m=json.loads(path.read_text(encoding='utf-8'))
            if int(m.get('center_id',10))!=int(center_id) or m['max_step_days']>step:continue
            if m.get('ephemeris_model') and not current.get('allow_projected_ephemeris',False):continue
            saved=m.get('target_identity') or {}
            if body not in BODIES and (str(saved.get('id'))!=str(current['id']) or (saved.get('kind')=='small_body')!=(current.get('kind')=='small_body')):continue
            if m['end_jd']>start and m['start_jd']<end:intervals.append((m['start_jd'],m['end_jd']))
        except (OSError,ValueError,KeyError,TypeError):continue
    cursor=start;missing=[]
    for a,b in sorted(intervals):
        if b<=cursor:continue
        if a>cursor+1e-9:missing.append((cursor,min(a,end)))
        cursor=max(cursor,b)
        if cursor>=end-1e-9:break
    if cursor<end-1e-9:missing.append((cursor,end))
    return missing


@contextmanager
def download_slot(cache,cancel):
    # Preview threads and solver processes share one Horizons request slot.
    path=Path(cache)/'.system_horizons.lock';path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+b') as f:
        if path.stat().st_size==0:f.write(b'0');f.flush()
        held=False
        try:
            while not held:
                if cancel():raise InterruptedError('Stopped while waiting for the JPL download slot')
                try:
                    f.seek(0)
                    if os.name=='nt':
                        import msvcrt
                        msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
                    else:
                        import fcntl
                        fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                    held=True
                except (BlockingIOError,OSError):time.sleep(.1)
            yield
        finally:
            if held:
                f.seek(0)
                if os.name=='nt':
                    import msvcrt
                    msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(),fcntl.LOCK_UN)


def cached_vectors(cache,body,start,end,step,progress,cancel,center_id=10):
    center_id=int(center_id);subdir=None if center_id==10 else f'system_relative/{center_id}'
    folder=Path(cache)/subdir if subdir else Path(cache)
    step=max(1,math.floor(step*1440+1e-9))/1440
    def read(a,b):return Ephemerides(folder,[body],a,b,step,center_id=center_id)
    try:ep=read(start,end)
    except ValueError as original_error:
        gaps=missing_ranges(folder,body,start,end,step,center_id)
        if not gaps:
            # A preview/download worker may have filled the gap after our first
            # read. Recheck before reporting a genuine corrupt-cache failure.
            try:read(start,end)
            except ValueError as error:raise ValueError('Cached JPL vectors cover the dates but failed validation: '+str(error)) from error
        requests=[]
        # Coarse parent-relative moon tables can cover months in one request.
        # Keep the single shared request slot and cancellation between chunks.
        rows_per_chunk=6000 if center_id!=10 else 1800
        span=min(180.,max(step*3,step*rows_per_chunk));origin=JD0
        for a,b in gaps:
            cursor=a
            while cursor<b-1e-9:
                edge=origin+(math.floor((cursor-origin)/span)+1)*span
                stop=min(b,max(cursor+step*3,edge));requests.append((cursor,stop));cursor=stop
        for number,(cursor,stop) in enumerate(requests,1):
            if cancel():raise InterruptedError('Stopped while downloading JPL moon vectors')
            try:read(cursor,stop)
            except ValueError:
                label=f'{body} relative to center {center_id}' if center_id!=10 else body+' relative to Sun'
                message=f'Downloading missing JPL {label}: {calendar(cursor)[:10]} to {calendar(stop)[:10]} (chunk {number}/{len(requests)})'
                for attempt in range(3):
                    if cancel():raise InterruptedError('Stopped while downloading JPL vectors')
                    try:
                        with download_slot(cache,cancel):
                            try:read(cursor,stop)
                            except ValueError:
                                progress(message,phase='moon_ephemerides' if center_id!=10 else 'planet_patch_ephemerides',body=body,center_id=center_id,download_chunk=number,download_start_jd_tdb=cursor,download_end_jd_tdb=stop)
                                fetch(folder,body,cursor,stop,step,center_id=center_id)
                        break
                    except (IncompleteRead,TimeoutError,OSError):
                        if attempt==2:raise
                        progress(message+f' · interrupted response, retry {attempt+1}/2',phase='ephemeris_retry',body=body,center_id=center_id)
                read(cursor,stop)
        ep=read(start,end)
    else:
        progress(f'Using cached JPL {body} vectors; no download needed.',phase='ephemerides_cached',body=body,center_id=center_id)
    if subdir:ep.manifest[body]=[dict(row,cache_subdir=subdir,center_id=center_id,frame='parent_relative') for row in ep.manifest[body]]
    return ep
