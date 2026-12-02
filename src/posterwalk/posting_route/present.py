from collections import Counter


class Disposition:
    def __init__(self, frame, query, retrieved, decided):
        self.route_size = frame.size
        self.visits = []
        self.denials = Counter()
        self.bag = set()
        self.query_terms = frozenset(query.positive)
        self.edition = decided.edition
        self.routes = dict(retrieved.route_counts)
        self.total = len(retrieved.hits)
        self.population = retrieved.pool_size
        self.approved = len(decided.allowed)
        for blocked in decided.withheld:
            self.denials[blocked.reason] += 1
        if self.approved+sum(self.denials.values()) != self.total:
            raise RuntimeError('disposition count changed during publication')
        for position,item in enumerate(decided.allowed[:self.route_size],1):
            entity = item.hit.row
            self.bag.update(item.hit.overlap)
            self.visits.append({'rank':position,'key':entity['key'],'label':entity['label'],
                                'details':dict(item.details),'revision':entity['revision'],
                                'group':entity['group'],'reason':item.reason,'score':round(item.value,6),
                                'sources':list(item.hit.routes),'matched':list(item.hit.overlap),'until':entity['closes']})

    def metrics(self):
        ratio = len(self.bag & self.query_terms)/len(self.query_terms) if self.query_terms else 0.0
        return {'eligible':self.approved,'considered':self.total,'query_coverage':ratio,
                'indexed':self.population,'withheld':sum(self.denials.values()),'rendered':len(self.visits)}


def compile_result(frame, query, retrieved, decided):
    checklist = Disposition(frame, query, retrieved, decided)
    return checklist.visits, checklist.denials, checklist.metrics()


from collections import Counter
from dataclasses import asdict

from .contracts import Receipt
from ..primitives import Problem


def render(frame, terms, retrieval, policy):
    if terms.edition != policy.edition or retrieval.edition != terms.edition:
        raise Problem('RECEIPT_VERSION_MISMATCH', status=409)
    entries, reasons, metrics = compile_result(frame, terms, retrieval, policy)
    receipt = {'status':'matched' if entries else 'insufficient_evidence', 'operation':'plan-walk',
               'rows':entries, 'metrics':metrics, 'filters':dict(sorted(reasons.items())),
               'query':{'effective':terms.changed,'follows_context':terms.carried,
                        'changes':[asdict(span) for span in terms.rewrites]},
               'business_checks':policy.review,'retrieval_paths':retrieval.route_counts, 'versions':{'terms':terms.edition,'index':retrieval.edition,
                   'policy':policy.edition,'receipt':policy.edition},
               'business_result':operational_view(entries,reasons,terms), 'posting_itinerary': posting_itinerary(entries,metrics)}
    return Receipt(policy.edition, terms.stamp, policy.signal_head, frame.request, receipt)


def operational_view(rows, suppressed, query):
    steps, elapsed = [], 0
    for place in rows:
        plan = place['details']
        minutes = plan['cumulative_minutes']-elapsed
        elapsed = plan['cumulative_minutes']
        steps.append({'board':place['key'],'minutes':minutes,'stop':plan['sequence']})
    return {'steps':steps,'total_minutes':elapsed,
            'missing_neighborhoods':rows[-1]['details']['essential_missing'] if rows else None}


def posting_itinerary(rows, stat):
    issued = tuple(row for row in rows if row['revision'] > 0)
    minutes_for_whole_route = max((line['details']['cumulative_minutes'] for line in issued if line['details'].get('cumulative_minutes') is not None),default=None)
    scoped = {}
    for delivered in issued:
        bucket = delivered['group']
        row = {'record':delivered['key'], 'revision':delivered['revision'], 'reason':delivered['reason']}
        scoped.setdefault(bucket,[]).append(row)
    return {'minutes_for_whole_route':minutes_for_whole_route,'issued_by_group':scoped,'omitted_candidates':stat['eligible']-stat['rendered']}
