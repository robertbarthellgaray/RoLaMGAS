import unittest
from system_tour_checkpoint import search_with_checkpoints,final_cancel
from system_ops_resonance import useful,moon_orbit_distance,score
from system_ops import normalize_options


class CheckpointTests(unittest.TestCase):
    def test_late_keep_request_does_not_claim_a_different_completed_branch(self):
        from gui import App
        from unittest.mock import Mock
        from pathlib import Path
        app=object.__new__(App)
        app._system_ops_output=Mock(return_value=(Path('.'),Path('.')))
        app.system_ops_status=Mock(return_value={'state':'finished','report':{'complete':True,'checkpoint_id':'b'*32}})
        with self.assertRaisesRegex(ValueError,'earlier revision could not be retained'):
            app.stop_system_ops('run','candidate','job','a'*32)
        result=app.stop_system_ops('run','candidate','job','b'*32)
        self.assertFalse(result['stopping'])

    def test_stop_keeps_requested_visible_branch_not_latest_beam_branch(self):
        reports=[]
        cancel=lambda:True
        cancel.keep_checkpoint=lambda:reports[0]['_checkpoint_id']
        def search(publish):
            publish({'encounters':[{'body':'Titan'}],'burns':[]})
            publish({'encounters':[{'body':'Rhea'}],'burns':[]})
            raise InterruptedError()
        result=search_with_checkpoints(search,lambda t:reports.append(t),cancel,lambda *a,**k:None)
        self.assertEqual(result['encounters'],[{'body':'Titan'}])
        self.assertEqual(result['_frozen_checkpoint'],reports[0]['_checkpoint_id'])
        self.assertFalse(final_cancel(cancel,result)())

    def test_plain_cancel_never_promotes_partial_tour(self):
        with self.assertRaises(InterruptedError):
            search_with_checkpoints(lambda p:(_ for _ in ()).throw(InterruptedError()),None,lambda:True,lambda *a,**k:None)

    def test_plain_stop_retains_last_connected_branch_for_full_final_audit(self):
        def search(publish):
            publish({'encounters':[{'body':'Ganymede'}],'burns':[]})
            raise InterruptedError('Stopped')
        result=search_with_checkpoints(search,None,lambda:True,lambda *a,**k:None)
        self.assertEqual(result['encounters'],[{'body':'Ganymede'}])
        self.assertTrue(result['_frozen_checkpoint'])
        self.assertFalse(final_cancel(lambda:True,result)())
        self.assertNotIn('complete',result)  # Caller must still run its full audit.

    def test_worker_allows_audited_auto_retained_stop_to_finish(self):
        import tempfile,json
        from pathlib import Path
        from ephemeris import atomic_json
        from system_ops_worker import execute
        with tempfile.TemporaryDirectory() as temp:
            out=Path(temp);atomic_json(out/'candidate.json',{});atomic_json(out/'config.json',{})
            atomic_json(out/'request.json',dict(candidate_file=str(out/'candidate.json'),config_file=str(out/'config.json'),options={}))
            def runner(request,folder,progress,cancel):
                def search(publish):
                    publish(dict(encounters=[dict(body='Callisto')]))
                    (folder/'stop.request').touch()
                    raise InterruptedError()
                tour=search_with_checkpoints(search,None,cancel,progress)
                self.assertFalse(final_cancel(cancel,tour)())
                return dict(complete=True,numerical_validation_passed=True,kept_checkpoint=tour['_frozen_checkpoint'])
            result=execute(out/'request.json',runner=runner)
            self.assertTrue(result['complete'])
            self.assertEqual(json.loads((out/'status.json').read_text())['state'],'finished')

    def test_unknown_revision_is_not_silently_replaced(self):
        cancel=lambda:True
        cancel.keep_checkpoint=lambda:'f'*32
        with self.assertRaisesRegex(ValueError,'no longer retained'):
            search_with_checkpoints(lambda p:(_ for _ in ()).throw(InterruptedError()),None,cancel,lambda *a,**k:None)


class ObjectiveTests(unittest.TestCase):
    def test_priority_keeps_other_moons_selected(self):
        options=normalize_options({'moon_ids':['601','606'],'priority_moon_id':'606'},'Saturn')
        self.assertEqual(options['moon_ids'],['601','606'])
        self.assertEqual(options['priority_moon_name'],'Titan')
        with self.assertRaisesRegex(ValueError,'selected encounter'):
            normalize_options({'moon_ids':['601'],'priority_moon_id':'606'},'Saturn')

    def test_circularize_rejects_shrink_with_unchanged_eccentricity(self):
        before=dict(apoapsis_km=1000000.,periapsis_km=100000.,eccentricity=.818)
        after=dict(apoapsis_km=500000.,periapsis_km=50000.,eccentricity=.818)
        self.assertFalse(useful(before,after,'circularize'))
        self.assertTrue(useful(before,after,'shrink_apoapsis'))

    def test_moon_match_penalizes_circularization_below_moon(self):
        target=dict(periapsis_km=1200000.,apoapsis_km=1240000.)
        close=dict(periapsis_km=1150000.,apoapsis_km=1300000.)
        too_small=dict(periapsis_km=100000.,apoapsis_km=101000.)
        self.assertLess(moon_orbit_distance(close,target),moon_orbit_distance(too_small,target))
        # Goal is a circular orbit at the moon's SMA, not a copy of its
        # eccentric orbit; matching its periapsis/apoapsis is not zero cost.
        circular=dict(periapsis_km=1220000.,apoapsis_km=1220000.)
        self.assertEqual(moon_orbit_distance(circular,target),0.)


if __name__=='__main__':unittest.main()
