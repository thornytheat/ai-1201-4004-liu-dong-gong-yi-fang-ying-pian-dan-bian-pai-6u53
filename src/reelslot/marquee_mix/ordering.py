from collections import Counter
from dataclasses import replace
from ..domain import integer, number, terms
from .contracts import Selection


def weighted_tags(item):
    genre = set(terms(item.record.group))
    return genre | {word for tag in item.record.tags for word in terms(tag)}


def choose(query, offers, source, tune, config):
    penalty = number(config.get('similarity_penalty', .18), 'redundancy penalty', 0, 1)
    urgent_before = integer(config.get('urgent_seconds', 900), 'urgency horizon', 1, 86400)
    remaining = {item.record.key:item for item in offers}
    selected = []
    groups = Counter()
    categories = Counter()
    words = {item.record.key:weighted_tags(item) for item in offers}
    while remaining and len(selected) < query.limit:
        next_batch = []
        for identity, candidate in remaining.items():
            group = candidate.record.group
            if groups[group] >= tune.diversity:
                continue
            relevant, fresh = tune.values(candidate, query)
            overlap = max((len(words[identity] & words[used.record.key]) /
                           max(1, len(words[identity] | words[used.record.key])) for used in selected), default=0)
            wait = max(0, candidate.record.until-query.at)
            expiring = max(0, 1 - wait / urgent_before)
            utility = relevant/(1+relevant) + .2*fresh + .12*expiring - penalty*overlap
            print_evidence = candidate.print_evidence | {'freshness':round(fresh, 5), 'redundancy':round(overlap, 5),
                                        'expires_in':wait, 'group':group}
            next_batch.append(replace(candidate, score=utility, print_evidence=print_evidence))
        if not next_batch:
            break
        winner = min(next_batch, key=lambda item:(-item.score,item.record.key))
        groups[winner.record.group] += 1
        categories.update(words[winner.record.key])
        selected.append(winner)
        remaining.pop(winner.record.key)
    return Selection(tuple(selected), {'group_counts':dict(groups),'distinct_terms':len(categories),
                                       'unused_candidates':len(remaining)})


def decision_metrics(query, selected, tuning):
    seen = Counter(item.record.group for item in selected.chosen_prints)
    size = sum(seen.values())
    repeated = sum(n*(n-1) for n in seen.values())
    diversity = 1-repeated/(size*(size-1)) if size > 1 else 0
    urgency = [item.print_evidence.get('expires_in', 0) for item in selected.chosen_prints]
    return {'groups':len(seen),'different_group_fraction':round(diversity,6),
            'soonest_expiry_seconds':min(urgency,default=None),'cap':tuning.diversity}




def final_policy(query, chosen):
    from dataclasses import replace

    scene_change = query.screening_constraints.get('turnover_minutes',5)
    window = query.screening_constraints.get('block_minutes',120)
    available = sorted({copy.record.until for copy in chosen.chosen_prints})
    expiry = []
    fitted = {}
    rows = []
    for item in chosen.chosen_prints:
        runtime = item.record.license_data.get('runtime_minutes',0)
        minimum = max(0,min(window,(item.record.until-query.at)//60))
        costs = runtime+scene_change
        room_s = item.record.license_data.get('venue_limit')
        usable = runtime<=minimum and runtime>0
        if usable:
            expiry.append(item.record.until)
            fitted[item.record.group] = fitted.get(item.record.group,0)+runtime
        room = {'runtime_minutes':runtime,'first_or_later_cost':(runtime,costs),'legal_minutes_left':minimum,
                'fits_as_first_reel':usable,'audience_limit':room_s}
        rows.append(replace(item,print_evidence=item.print_evidence | {'programme_window':room}))
    return replace(chosen,chosen_prints=tuple(rows),block_summary=chosen.block_summary | {
        'reel_deadline_histogram':{str(t):sum(c.record.until==t for c in chosen.chosen_prints) for t in available},
        'running_minutes_by_theme':fitted,'earliest_screening_expiry':min(expiry,default=None)})
