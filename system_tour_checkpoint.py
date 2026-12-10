"""Retain the displayed connected branch when a running search is stopped."""
import copy
import uuid


def search_with_checkpoints(search,on_best,cancel,progress):
    checkpoints={}
    def publish(tour):
        token=uuid.uuid4().hex
        tour['_checkpoint_id']=token
        checkpoints[token]=copy.deepcopy(tour)
        # Register before writing: a stop during publication must still retain
        # exactly the revision the browser read, not a different beam branch.
        if on_best:on_best(tour)
        while len(checkpoints)>32:del checkpoints[next(iter(checkpoints))]
    try:
        result=search(publish)
        if getattr(cancel,'keep_checkpoint',lambda:None)():raise InterruptedError()
        return result
    except InterruptedError:
        token=getattr(cancel,'keep_checkpoint',lambda:None)()
        if not token:
            if not checkpoints:raise
            token=next(reversed(checkpoints))
        if token not in checkpoints:
            raise ValueError('Displayed tour checkpoint is no longer retained. Saved outputs were preserved; refresh before retrying.') from None
        result=copy.deepcopy(checkpoints[token])
        result['_frozen_checkpoint']=token
        progress('Search stopped. Checking the retained displayed tour for export and continuation...',phase='retained_tour_audit')
        return result
    except ValueError as error:
        if str(error)!='Kepler iteration failed' or not checkpoints:raise
        # Only recover a branch that was already connected and published.
        # The caller still performs its normal full final audit before it can
        # become a complete/exportable tour.
        result=copy.deepcopy(next(reversed(checkpoints.values())))
        result['_numerical_recovery']=str(error)
        progress('A trial coast failed numerically; auditing the last connected tour instead.',phase='retained_tour_audit')
        return result


def final_cancel(cancel,tour):
    # A retained branch still receives the full clearance/continuity audit.
    # The stop request ends exploration; it must not cancel that final audit.
    return (lambda:False) if tour.get('_frozen_checkpoint') else cancel
