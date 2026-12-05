"""Isolated, cancellable worker for a local patched-conic moon tour."""
import bootstrap  # noqa: F401
import argparse
import hashlib
import json
import os
from pathlib import Path
import threading
import time
import traceback
from ephemeris import atomic_json


def execute(request_file, runner=None, heartbeat_seconds=1.):
    request_file=Path(request_file).resolve();output=request_file.parent
    output.mkdir(parents=True,exist_ok=True)
    started=time.time();finished=threading.Event();lock=threading.RLock()
    status=dict(state='running',message='Preparing system exploration...',started_unix=started,pid=os.getpid(),phase='preparing')

    def progress(message,**details):
        # Only this worker owns terminal state; numerical progress cannot claim success.
        details={key:value for key,value in details.items() if key not in ('state','pid','started_unix')}
        with lock:
            status.update(details,message=str(message),elapsed_seconds=time.time()-started,updated_unix=time.time())
            atomic_json(output/'status.json',dict(status))

    def heartbeat():
        while not finished.wait(heartbeat_seconds):
            with lock:progress(status['message'])

    cancelled=lambda:(output/'stop.request').exists()
    thread=threading.Thread(target=heartbeat,daemon=True);thread.start()
    try:
        request=json.loads(request_file.read_text(encoding='utf-8'))
        if not isinstance(request,dict) or not isinstance(request.get('options',{}),dict):raise ValueError('Invalid system exploration request')
        for field in ('candidate_file','config_file'):
            if not isinstance(request.get(field),str) or not Path(request[field]).is_file():raise ValueError('System exploration '+field+' not found')
        if cancelled():raise InterruptedError('System exploration stopped before calculation')
        digest=hashlib.sha256(Path(request['candidate_file']).read_bytes()).hexdigest()
        if request.get('source_candidate_sha256') and request['source_candidate_sha256']!=digest:raise ValueError('Source candidate checksum changed before system exploration')
        if runner is None:
            from system_ops import run
            runner=run
        progress('Starting capture and moon encounter search...',phase='searching')
        report=runner(request,output,progress,cancelled)
        if cancelled():raise InterruptedError('System exploration stopped; completed outputs are preserved')
        if not isinstance(report,dict):raise ValueError('System exploration returned no report')
        # Save the report even for a capture-only result. The numerical module
        # determines whether moon assists, safety and requested limits passed.
        report.setdefault('source_candidate_sha256',digest)
        atomic_json(output/'report.json',report)
        status.update(state='finished',phase='complete')
        progress(report.get('message') or 'System exploration finished; inspect capture, encounter and burn results.')
        return report
    except InterruptedError as error:
        status.update(state='stopped',phase='stopped');progress(str(error));return None
    except Exception as error:
        traceback.print_exc()
        atomic_json(output/'error.json',dict(error_type=type(error).__name__,message=str(error),traceback=traceback.format_exc()))
        status.update(state='failed',phase='failed');progress(str(error));raise
    finally:
        finished.set();thread.join(timeout=3.)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--request',required=True)
    execute(parser.parse_args().request)


if __name__=='__main__':main()
