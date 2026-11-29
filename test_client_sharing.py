"""Exercise the actual upload queue, persistence and proximity rules without networking."""
import bootstrap
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import tempfile,unittest
import community as lib


def record(i=1,shift=0,**metrics):
    m=dict(launch_c3_km2_s2=28.,total_dsm_kms=.6,arrival_vinf_kms=5.,max_vinf_mismatch_mps=0.,duration_years=12.)
    m.update(metrics)
    return dict(id=f'{i:064x}',sequence='EdvEJU',body_ids=['399','399','599','799'],
        dates_jd_tdb=[2460000.+shift,2460700.+shift,2461400.+shift,2464400.+shift],
        classification='pass',metrics=m,dsm_controls=[dict(leg_index=0,fraction=.5)],branches=[[0,True]]*3)

class ClientSharingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);(self.root/'community_seed_catalog.json').write_text('{"candidates":[]}')
        for name,value in [('DATA_ROOT',self.root),('RESOURCE_ROOT',self.root),('SHARE_SETTLE_SECONDS',60.)]:
            p=patch.object(lib,name,value);p.start();self.addCleanup(p.stop)
        self.pref=dict(share_candidates=True,use_candidates=True,endpoint='https://example.test')
        p=patch.object(lib,'settings',side_effect=lambda:self.pref);p.start();self.addCleanup(p.stop)
        p=patch('trajectory_prefixes.public_records',side_effect=lambda q,c,r:q['records']);p.start();self.addCleanup(p.stop)
        self.sent=[]
        def exchange(url,body):
            self.sent.extend(deepcopy(body['candidates']))
            return dict(accepted=len(body['candidates']),ids=[r['id'] for r in body['candidates']])
        p=patch.object(lib,'exchange',side_effect=exchange);self.network=p.start();self.addCleanup(p.stop)
    def sync(self):return lib.CommunitySync({},[{'id':'EdvEJU'}])
    def offer(self,s,*rows):s.offer(dict(sequence='EdvEJU',launch_c3_km2_s2=28.,records=list(rows)))
    def finish(self,s):s.close();s.thread.join(3);self.assertFalse(s.thread.is_alive())
    def test_thousand_nearby_updates_send_one_and_leave_input_unchanged(self):
        rows=[record(i+1,shift=i/200.,launch_c3_km2_s2=28.-i/4000.) for i in range(1000)];original=deepcopy(rows)
        s=self.sync()
        for row in rows:self.offer(s,row)
        self.finish(s);self.assertEqual(len(self.sent),1);self.assertEqual(self.sent[0]['id'],rows[-1]['id']);self.assertEqual(rows,original)
    def test_history_prevents_new_search_repeat_but_keeps_major_improvement(self):
        a=self.sync();self.offer(a,record());self.finish(a)
        b=self.sync();self.offer(b,record(2,shift=2));self.finish(b);self.assertEqual(len(self.sent),1)
        c=self.sync();self.offer(c,record(3,shift=2,launch_c3_km2_s2=25.));self.finish(c);self.assertEqual(len(self.sent),2)
    def test_real_tradeoffs_and_other_encounter_dates_survive(self):
        variants=[record(),record(2,shift=9),record(3,arrival_vinf_kms=4.),record(4,total_dsm_kms=.4)]
        variants.append(record(5));variants[-1]['dates_jd_tdb'][2]+=30
        variants.append(record(6));variants[-1]['branches'][0]=[1,True]
        s=self.sync()
        for row in variants:self.offer(s,row)
        self.finish(s);self.assertEqual(len(self.sent),len(variants))
    def test_pass_upgrade_and_prefixes_use_same_filter(self):
        yellow=record();yellow['classification']='yellow'
        a=self.sync();self.offer(a,yellow);self.finish(a)
        b=self.sync();self.offer(b,record(2,shift=1),record(3,shift=2));self.finish(b)
        self.assertEqual(len(self.sent),2);self.assertEqual(self.sent[-1]['classification'],'pass')
    def test_failed_upload_is_not_remembered(self):
        self.network.side_effect=OSError('offline');a=self.sync();self.offer(a,record());self.finish(a)
        self.assertFalse((self.root/'community_upload_history.json').exists())
        self.network.side_effect=lambda url,body:dict(accepted=len(body['candidates']),ids=[r['id'] for r in body['candidates']])
        b=self.sync();self.offer(b,record());self.finish(b);self.assertTrue((self.root/'community_upload_history.json').exists())
    def test_unacknowledged_http_success_is_not_remembered(self):
        self.network.side_effect=lambda *args:{'accepted':0,'ids':[]}
        a=self.sync();self.offer(a,record());self.finish(a);self.assertFalse((self.root/'community_upload_history.json').exists())
    def test_server_canonical_id_is_acknowledged_and_prevents_repeat(self):
        import json
        self.network.side_effect=lambda url,body:dict(accepted=len(body['candidates']),ids=['f'*64 for r in body['candidates']])
        a=self.sync();self.offer(a,record());self.finish(a)
        saved=json.loads((self.root/'community_upload_history.json').read_text())
        self.assertEqual(next(iter(saved['endpoints'].values()))[0]['id'],record()['id'])
        b=self.sync();self.offer(b,record(2,shift=2));self.finish(b)
        self.assertEqual(self.network.call_count,1)
    def test_malformed_receipts_are_not_remembered(self):
        for receipt in ({'accepted':True,'ids':[record()['id']]},
                        {'accepted':1,'ids':'f'*64},
                        {'accepted':1,'ids':['not-a-hash']},
                        {'accepted':1,'ids':[]},
                        {'accepted':1,'ids':[None]},
                        {'accepted':1,'ids':['z'*64]}):
            with self.subTest(receipt=receipt):
                self.network.side_effect=lambda *args,response=receipt:response
                a=self.sync();self.offer(a,record());self.finish(a)
                self.assertFalse((self.root/'community_upload_history.json').exists())
    def test_bundled_record_and_nearby_copy_are_not_reshared(self):
        import json
        (self.root/'community_seed_catalog.json').write_text(json.dumps(dict(candidates=[record()])))
        s=self.sync();self.offer(s,record(2,shift=3));self.finish(s);self.network.assert_not_called()
    def test_opt_out_after_queueing_and_endpoint_switch(self):
        a=self.sync();self.offer(a,record());self.pref['share_candidates']=False;self.finish(a);self.network.assert_not_called()
        self.pref['share_candidates']=True;b=self.sync();self.pref['endpoint']='https://other.test';self.offer(b,record());self.finish(b);self.network.assert_not_called()

if __name__=='__main__':unittest.main()
