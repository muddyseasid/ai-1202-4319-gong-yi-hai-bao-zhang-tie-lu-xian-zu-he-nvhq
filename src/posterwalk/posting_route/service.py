from collections import Counter

from .present import render
from ..primitives import Problem, decode, fingerprint, stable


def stored(connection, owner, request):
    trace = connection.execute('''SELECT edition,signal_head,question,input_stamp,response FROM served_requests
        WHERE owner=:owner AND request_id=:request''',{'owner':owner,'request':request}).fetchone()
    if trace:
        out = dict(trace)
        out['result'] = decode(out.pop('response'))
        return out
    return None


def guard(connection, owner, request, message):
    current = fingerprint(message)
    note = stored(connection,owner,request)
    if not note or note['input_stamp'] == current:
        return note,current
    raise Problem('REQUEST_ID_CONFLICT','request',409)


def issue(connection, original, owner, stamp, frame, terms, retrieval, policy):
    response = render(frame,terms,retrieval,policy).summary()
    response_text = stable(response)
    if original is None:
        connection.execute('''INSERT INTO served_requests(owner,request_id,input_stamp,edition,signal_head,question,response)
            VALUES (?,?,?,?,?,?,?)''',(owner,frame.request,stamp,policy.edition,policy.signal_head,terms.original,response_text))
    elif response_text != stable(original['result']):
        connection.execute('UPDATE served_requests SET edition=?,signal_head=?,question=?,response=? WHERE owner=? AND request_id=?',
                           (terms.edition,policy.signal_head,terms.original,response_text,owner,frame.request))
    return response


def previous(connection, actor, follows):
    if follows:
        entry = connection.execute('SELECT question,edition FROM served_requests WHERE request_id=? AND owner=?',(follows,actor)).fetchone()
        if entry:
            return dict(entry)
    return None


def reconcile(connection, capacity=150):
    recent = connection.execute("SELECT response FROM served_requests ORDER BY rowid DESC LIMIT ?",(capacity,))
    receipts = tuple(decode(row[0]) for row in recent)
    reasons = Counter()
    for receipt in receipts:
        counts = receipt['metrics']
        if counts['considered'] != counts['eligible'] + counts['withheld']:
            raise RuntimeError('stored disposition does not reconcile')
        reasons.update(receipt['filters'])
    return {'recent_receipts':len(receipts),'outcomes':dict(Counter(r['status'] for r in receipts)),
            'by_edition':dict(Counter(str(r['edition']) for r in receipts)),
            'observed_signal_head':max((r['signal_head'] for r in receipts),default=0),
            'uncovered':sum(not r['metrics']['query_coverage'] for r in receipts),
            'reason_totals':dict(reasons),'posting_itinerary':inspect_foot_routes(receipts)}


def inspect_foot_routes(plans):
    from collections import Counter

    uncovered, districts, whole_routes = Counter(), Counter(), []
    for itinerary in plans:
        selected = itinerary['rows']
        if not selected:
            continue
        last_board = selected[-1]['details']
        uncovered.update(last_board['essential_missing'])
        districts.update(last_board['neighborhoods'])
        timeline = tuple(b['details']['sequence'] for b in selected)
        if timeline == tuple(range(1,len(selected)+1)) and itinerary['metrics']['eligible'] == len(selected):
            whole_routes.append(last_board['cumulative_minutes'])
    return {'complete_route_minutes': sorted(whole_routes), 'covered_neighborhoods': dict(districts),
            'uncovered_required_neighborhoods': dict(uncovered)}
