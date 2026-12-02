from ..primitives import Problem
from dataclasses import dataclass

from .contracts import allow, refuse


@dataclass(frozen=True)
class Tour:
    bonus: int
    covered: tuple[str, ...]
    route: tuple


def solve(pool, plan):
    essential = set(plan.essential)
    states = {(0,0,()): Tour(0, (), ())}
    for hit, cost in pool:
        site = hit.row['fields']
        block = site['block']
        for (spent, stops, names), partial in tuple(states.items()):
            if spent+cost > plan.max_minutes or spent+cost > site['open_minutes'] or stops >= plan.max_stops or block in names:
                continue
            segment = (spent+cost,stops+1,tuple(sorted((*names,block))))
            points = site['reach'] + (500 if block in essential else 0)
            trial = Tour(partial.bonus+points, segment[2], partial.route+((hit,spent+cost),))
            if segment not in states or states[segment].bonus < trial.bonus:
                states[segment] = trial
        if len(states)>2500:
            states = dict(sorted(states.items(),key=lambda pair:(-pair[1].bonus,pair[0]))[:2500])
    winner = min(states, key=lambda key:(-states[key].bonus,key))
    return states[winner]


def evaluate(hits, plan, frame, states, intent):
    pool, ignored = [], []
    for hit in hits:
        site = hit.row['fields']
        elapsed = site['walking_min']+site['service_min']
        if site['slot_cm'] < plan.fit_cm or site['permission'] != plan.authorization:
            ignored.append(refuse(hit, 'POSTING_SLOT_NOT_AUTHORIZED'))
        elif elapsed <= 0 or elapsed > min(plan.max_minutes,site['open_minutes']):
            ignored.append(refuse(hit, 'POSTING_DEADLINE_UNREACHABLE'))
        else:
            pool.append((hit, elapsed))
    # Required boards with the earliest closing time are considered first.
    pool.sort(key=lambda entry:(entry[0].row['fields']['open_minutes'],entry[0].row['key']))
    tour = solve(pool, plan)
    route_keys = {hit.row['key'] for hit, _ in tour.route}
    ignored.extend(refuse(hit,'ROUTE_BUDGET_OR_DUPLICATE_BLOCK') for hit, _ in pool if hit.row['key'] not in route_keys)
    approved = [allow(hit,'BOARD_IN_ITINERARY',float(tour.bonus), sequence=i, cumulative_minutes=minute,
                      neighborhoods=tour.covered, essential_missing=tuple(sorted(set(plan.essential)-set(tour.covered))))
                for i,(hit,minute) in enumerate(tour.route,1)]
    return approved + ignored



def poster_size(hit, requirements, frame):
    """The margin is recorded before combining boards into a route."""
    listing = hit.row
    row = listing['fields']
    value = row['slot_cm']-requirements.fit_cm
    return {
        'posting_width_margin_cm': round(value, 6),
        'published_slot_cm': row['slot_cm'],
        'listing_revision': listing['revision'],
        'record_opens': listing['opens'],
        'record_closes': listing['closes'],
    }


def verify_need(self):
    if len(self.essential)>self.max_stops:
        raise Problem('REQUIRED_BOARDS_EXCEED_ROUTE_SIZE')



def route_disposition(requirements, confirmed, excluded):
    review = {
        'maximum_minutes': requirements.max_minutes,
        'compulsory_neighborhoods': len(requirements.essential),
        'requested_width_cm': requirements.fit_cm,
    }
    effects = {reason:0 for reason in ('ROUTE_BUDGET_OR_DUPLICATE_BLOCK', 'POSTING_SLOT_NOT_AUTHORIZED')}
    measurements = {}
    for decision in confirmed:
        part = decision.details.get('cumulative_minutes')
        if part is not None:
            measurements[decision.hit.row['key']] = part
    for deferred in excluded:
        restriction = deferred.reason
        if restriction in effects:
            effects[restriction] += 1
    review['dispositions'] = effects
    review['observed_cumulative_minutes'] = measurements
    review['material_checks_complete'] = all(item.hit.row['revision']>0 for item in confirmed)
    return {'posting_authority':review}
