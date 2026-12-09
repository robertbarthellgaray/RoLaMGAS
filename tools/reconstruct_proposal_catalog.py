"""Re-solve published proposal budgets with local JPL vectors; checkpoint every case.

No upload. Only independently replayed, fully speed/turn-screened solutions become
importable trajectories. Unsuccessful fits remain diagnostics, never passing seeds.
"""
from pathlib import Path
import argparse,hashlib,itertools,json,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bootstrap
import numpy as np
from scipy.optimize import least_squares
from dynamics import Model,lambert,flyby
from ephemeris import Ephemerides,jd,calendar,atomic_json,BODIES
from mission_search import normalize,routes_for
from community import record_variables
from search_options import export_options
from study_resonant_transfers import physical_record,audit_coasts

ROOT=Path(__file__).resolve().parents[1]

def reconstruct(m,ep,out,attempts=60):
    bodies=m['bodies'];nl=len(bodies)-1;start=jd(m['launch_start']);total=sum(m['planet_leg_days'])
    floors=dict(Venus=300.,Earth=300.,Mars=200.,Jupiter=100000.,Saturn=50000.,Uranus=50000.) if bodies[-1]=='Neptune' else dict(Venus=200.,Earth=200.)
    rng=np.random.default_rng(123+sum(map(ord,m['id'])));began=time.monotonic();best=None;bestscore=np.inf
    energy_tolerance=m.get('c3_tolerance',.1)
    arrival_center=jd(m['arrival_date'])+.5 if m.get('arrival_date') else None
    def timing_error(dates):
        if arrival_center is not None:return dates[-1]-arrival_center,.49999
        return dates[-1]-dates[0]-total,2.
    # This pass reconstructs ballistic rows. PF/Mid/Lev need explicit burn models.
    if m.get('source_burn_kind') or m.get('dsm_legs'):
        return dict(id=m['id'],status='requires_explicit_source_burn',source=m)
    def evaluate(z,branches):
        days=z[:nl]*1000.;dates=start+z[-1]+np.r_[0.,np.cumsum(days)]
        states=[ep.state(b,float(t)) for b,t in zip(bodies,dates)];legs=[lambert(a[:3],b[:3],float(d),br) for a,b,d,br in zip(states,states[1:],days,branches)]
        fs=[flyby(bodies[i],legs[i-1][1]-states[i][3:],legs[i][0]-states[i][3:],floors.get(bodies[i],200.),.1) for i in range(1,nl)]
        energy=float(np.sum((legs[0][0]-states[0][3:])**2));vinf=float(np.linalg.norm(legs[-1][1]-states[-1][3:]))
        return dates,energy,vinf,fs
    def residual(z,branches):
        try:
            dates,c3,vinf,fs=evaluate(z,branches)
            time_error,time_allowance=timing_error(dates)
            return np.array([*(v for f in fs for v in ((f['vinf_in_kms']-f['vinf_out_kms'])/.1,min(0.,f['turn_margin_deg']-.01)/5)),
                np.sign(c3-m['c3'])*max(0.,abs(c3-m['c3'])-energy_tolerance)/2.,np.sign(time_error)*max(0.,abs(time_error)-time_allowance)/5.,max(0.,abs(vinf-m['vinf'])-.06)/.25])
        except (ValueError,RuntimeError,AssertionError,OverflowError,ZeroDivisionError,FloatingPointError):return np.full(2*(nl-1)+3,1e5)
    bounds=[]
    for i,(a,b) in enumerate(zip(bodies,bodies[1:])):
        if b=='Venus':lo,hi=(50.,900.) if a!=b else (180.,1400.)
        elif b=='Earth':lo,hi=(40.,1200.) if a!=b else (280.,1900.)
        elif b=='Mars':lo,hi=80.,1000.
        elif b=='Jupiter':lo,hi=250.,2000.
        elif b=='Saturn':lo,hi=500.,3500.
        else:lo,hi=1500.,6500.
        bounds.append((lo/1000,hi/1000))
    lower=np.array([b[0] for b in bounds]+[0.]);upper=np.array([b[1] for b in bounds]+[.99999])
    options=[]
    for a,b in zip(bodies,bodies[1:]):options.append([(0,True)]+([(1,True),(1,False),(2,True),(2,False)] if a==b or {a,b}<={'Earth','Venus'} else []))
    combos=list(itertools.product(*options))
    from search_fast_saturn import bracket_roots
    first_roots=[];s0=ep.state(bodies[0],start+.5)
    for br in options[0]:
        def energy(d):
            va,_=lambert(s0[:3],ep.state(bodies[1],start+.5+d)[:3],d,br)
            return float(np.sum((va-s0[3:])**2)-m['c3'])
        for d in bracket_roots(energy,lower[0]*1000,upper[0]*1000,2.):first_roots.append((br,d))
    print(m['id'],'departure roots',first_roots,flush=True)
    previous=out/(m['id']+'_best.json');prior=json.loads(previous.read_text()) if previous.exists() else None
    for trial in range(attempts):
        branches=combos[trial%len(combos)];days=np.array(m['planet_leg_days'],float)
        if trial:
            days[:-1]*=rng.uniform(.55,1.6,nl-1);days[-1]=total-sum(days[:-1])
            if trial%3==0:
                for i,(a,b) in enumerate(zip(bodies,bodies[1:])):
                    if a==b:days[i]=rng.choice([1,2,3,4])*({'Earth':365.256,'Venus':224.701}[a])+rng.uniform(-20,20)
                days[-1]=total-sum(days[:-1])
        if first_roots:
            first,d=first_roots[trial%len(first_roots)];branches=(first,)+combos[(trial//len(first_roots))%len(combos)][1:];days[0]=d
            for i,br in enumerate(branches[1:],1):
                if br[0] and days[i]<250*br[0]:days[i]=350*br[0]+rng.uniform(50,250)
            days[-1]=total-sum(days[:-1])
        if prior and trial%8==0:
            days=np.diff(prior['dates_jd_tdb']);branches=tuple(tuple(b) for b in prior['branches'])
            days[:-1]*=rng.uniform(.98,1.02,nl-1);days[-1]=total-sum(days[:-1])
        z=np.clip(np.r_[days/1000,.5],lower+1e-7,upper-1e-7)
        fit=least_squares(residual,z,args=(branches,),bounds=(lower,upper),max_nfev=180,diff_step=2e-6,ftol=1e-9,xtol=1e-10,gtol=1e-9)
        score=float(np.linalg.norm(fit.fun))
        if score<bestscore:
            bestscore=score
            try:
                dates,c3,vinf,fs=evaluate(fit.x,branches)
                best=dict(id=m['id'],status='not_reproduced',source=m,residual_norm=score,dates_jd_tdb=dates.tolist(),dates=[calendar(t) for t in dates],branches=[list(b) for b in branches],c3=c3,vinf=vinf,flybys=fs,elapsed_seconds=time.monotonic()-began,attempts=trial+1)
                atomic_json(out/(m['id']+'_best.json'),best)
                print(m['id'],trial,'score',round(score,4),'C3',round(c3,4),'gap m/s',round(max((f['speed_mismatch_mps'] for f in fs),default=0.),4),flush=True)
            except (ValueError,RuntimeError):pass
        if best and abs(best['c3']-m['c3'])<energy_tolerance+.05 and abs(timing_error(best['dates_jd_tdb'])[0])<timing_error(best['dates_jd_tdb'])[1]+1e-6 and all(f['passes_turn_screen'] and f['speed_mismatch_mps']<.1 for f in best['flybys']):
            dates=best['dates_jd_tdb'];seq=m['sequence']
            config=normalize(dict(target=bodies[-1],sequences=[seq],launch_start=calendar(dates[0])[:19],launch_end=calendar(dates[0])[:19],event_windows_jd=[[t,t] for t in dates],min_c3=max(0.,m['c3']-energy_tolerance-.1),max_c3=m['c3']+energy_tolerance+.1,max_years=total/365.25+.02,max_arrival_vinf_kms=m['vinf']+.15,max_dsm_kms=.001,vinf_tolerance_mps=.1,minimum_altitude_km=floors,max_venus_c3=None,route_overrides={seq:dict(leg_days=[[1.,10000.]]*nl,branch_options=[[b] for b in best['branches']])}))
            model=Model(routes_for(config)[0],config,ep);record=dict(schema_version=1,sequence=seq,body_ids=[str(BODIES[b][0]) for b in bodies],dates_jd_tdb=dates,branches=best['branches'],dsm_controls=[])
            x,bb=record_variables(record,model);q=model.evaluate(x,bb)
            if not model.accepted(q):continue
            audit=audit_coasts(q)
            if not audit['passed']:raise ValueError('Independent coast audit failed')
            q.update(id=hashlib.sha256(json.dumps(record,sort_keys=True).encode()).hexdigest()[:12],status='passes_configured_patched_conic_screen',study_config=config,reference=m)
            folder=out/m['id'];folder.mkdir(exist_ok=True);atomic_json(folder/'candidate.json',q);atomic_json(folder/'settings.json',config)
            document=export_options(config)['document'];document.update(trajectory=physical_record(q,config),display_name=m['name']+' — JPL reconstruction')
            atomic_json(folder/'import-trajectory.json',document);atomic_json(folder/'audit.json',audit)
            best.update(status='reproduced',candidate=q,audit=audit);atomic_json(out/(m['id']+'_best.json'),best)
            print('REPRODUCED',m['id'],seq,flush=True);return best
    return best or dict(id=m['id'],status='no_finite_fit')

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--ids',nargs='+');p.add_argument('--attempts',type=int,default=60);p.add_argument('--cache',type=Path,default=ROOT/'cache');p.add_argument('--output',type=Path,default=ROOT/'research/proposal_reconstructions');a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    rows=json.loads((ROOT/'departure_seeds/neptune_titan_proposals.json').read_text(encoding='utf-8'))['missions']
    rows=[m for m in rows if (not a.ids or m['id'] in a.ids) and not m.get('source_burn_kind') and not m.get('dsm_legs')]
    for m in rows:
        try:
            t=jd(m['launch_start']);ep=Ephemerides(a.cache,list(dict.fromkeys(m['bodies'])),t-2,t+sum(m['planet_leg_days'])+300,1.)
            result=reconstruct(m,ep,a.output,a.attempts)
        except (ValueError,RuntimeError) as exc:result=dict(id=m['id'],status='failed',error=str(exc));print(result,flush=True)
        atomic_json(a.output/(m['id']+'_result.json'),result)

if __name__=='__main__':main()
