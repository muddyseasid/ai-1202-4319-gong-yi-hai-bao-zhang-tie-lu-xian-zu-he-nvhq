from collections import defaultdict
from ..primitives import Problem


def apply_changes(previous, incoming):
    additions = {row['key']:row for row in incoming if not row['withdraw']}
    cancellations = {row['key']:row for row in incoming if row['withdraw']}
    serialized = previous.rows
    unchanged = set()
    for identifier in additions.keys() | cancellations.keys():
        proposed = additions.get(identifier,cancellations.get(identifier))
        deleted_at = previous.tombstones.get(identifier,0)
        previous_row = serialized.get(identifier)
        current_rev = max(deleted_at,previous_row['revision'] if previous_row else 0)
        input_rev = proposed['revision']
        if current_rev != input_rev:
            if input_rev < current_rev:
                raise Problem('STALE_SOURCE_REVISION',identifier,409)
            continue
        matches_delete = identifier in cancellations and deleted_at == input_rev
        if proposed != previous_row and not matches_delete:
            raise Problem('EDITION_RECORD_CONFLICT',identifier,409)
        unchanged.add(identifier)
    added = additions.keys()-unchanged
    cancelled = cancellations.keys()-unchanged
    survivors = {ref:serialized[ref] for ref in sorted(serialized.keys()-cancelled)}
    output = survivors | {ref:additions[ref] for ref in added}
    erased = previous.tombstones | {ref:cancellations[ref]['revision'] for ref in cancelled}
    scope = {ref:entry for ref,entry in previous.scoped.items() if ref not in cancelled}
    scope |= {ref:additions[ref]['audience'] for ref in added}
    return output,erased,scope,sorted(added | cancelled),sorted(unchanged)


def recover_rows(active, archive):
    cancellations = {key for key, old in archive.rows.items() if active.tombstones.get(key,0) >= old['revision']}
    effective = archive.rows.keys()-cancellations
    restored = {}
    for ref in sorted(effective):
        source = archive.rows[ref]
        active_roles = active.scoped.get(ref, source['audience'])
        original_roles = source['audience']
        shared = [role for role in original_roles if ('all' in active_roles or role in active_roles)]
        if 'all' in original_roles:
            shared = active_roles
        restored[ref] = {**source,'audience':sorted(shared)}
    return restored, active.tombstones.copy(), active.scoped.copy()


def board_access(route):
    parameters = route['fields']
    open_minutes = min(parameters['open_minutes'], (route['closes']-route['opens'])//60)
    duration = parameters['walking_min'] + parameters['service_min']
    return open_minutes, duration


def summarize_change(before, after):
    districts = defaultdict(list)
    lost_budget, impossible = {}, []
    for board, venue in sorted(after.items()):
        conditions = venue['fields']
        open_minutes, duration = board_access(venue)
        if duration > open_minutes:
            impossible.append(board)
        else:
            district = conditions['block'], conditions['permission']
            districts[district].append({'board': board, 'visit_minutes': duration, 'free_minutes': open_minutes-duration,
                                        'panel_cm': conditions['slot_cm'], 'estimated_reach': conditions['reach']})
        if board in before:
            old_minutes, old_duration = board_access(before[board])
            if old_minutes-old_duration > open_minutes-duration:
                lost_budget[board] = old_minutes-old_duration-(open_minutes-duration)
    choices = [{'district': district, 'permission': permit, 'boards': options}
               for (district,permit), options in sorted(districts.items())]
    return {'posting_permissions': choices, 'shortened_visits_minutes': lost_budget,
            'visits_without_time_to_post': impossible, 'removed_boards': sorted(before.keys()-after.keys())}
