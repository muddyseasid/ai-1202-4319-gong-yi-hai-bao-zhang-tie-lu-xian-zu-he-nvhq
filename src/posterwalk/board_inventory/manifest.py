from collections import defaultdict

from .contracts import Listing
from ..primitives import Problem, fingerprint, integer, key, real, text, vector, words


from dataclasses import dataclass

@dataclass(frozen=True)
class BoardInventoryAttributes:
    block: str
    slot_cm: int
    permission: str
    open_minutes: int
    walking_min: int
    reach: int
    service_min: int

    @classmethod
    def read(cls, attributes):
        unknown = sorted(set(attributes) - {'block', 'slot_cm', 'permission', 'open_minutes', 'walking_min', 'reach', 'service_min'})
        if unknown:
            raise Problem('UNRECOGNIZED_ATTRIBUTE', unknown[0])
        if 'block' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'block')
        block = text(attributes['block'], 'block', 96)
        if 'slot_cm' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'slot_cm')
        slot_cm = integer(attributes['slot_cm'], 'slot_cm', 1, 500)
        if 'permission' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'permission')
        permission = text(attributes['permission'], 'permission', 96)
        if 'open_minutes' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'open_minutes')
        open_minutes = integer(attributes['open_minutes'], 'open_minutes', 1, 1440)
        if 'walking_min' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'walking_min')
        walking_min = integer(attributes['walking_min'], 'walking_min', 0, 720)
        if 'reach' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'reach')
        reach = integer(attributes['reach'], 'reach', 1, 1000)
        if 'service_min' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'service_min')
        service_min = integer(attributes['service_min'], 'service_min', 1, 720)
        return cls(
            block=block,
            slot_cm=slot_cm,
            permission=permission,
            open_minutes=open_minutes,
            walking_min=walking_min,
            reach=reach,
            service_min=service_min,
        )

    def export(self):
        return {
            'block': self.block,
            'slot_cm': self.slot_cm,
            'permission': self.permission,
            'open_minutes': self.open_minutes,
            'walking_min': self.walking_min,
            'reach': self.reach,
            'service_min': self.service_min,
        }


def walking_window(fields):
    if fields['service_min'] > fields['open_minutes']:
        raise Problem('POSTING_WINDOW_TOO_SHORT')


def validate_fields(fields, schema):
    verified = BoardInventoryAttributes.read(fields).export()
    walking_window(verified)
    return verified


def review_rows(stream, policy, market):
    versions = defaultdict(list)
    rejected = []
    for line, raw in enumerate(stream, 1):
        try:
            listing = Listing.read(raw, market)
            row = listing.envelope()
            if not listing.withdraw:
                row['fields'] = validate_fields(listing.fields, policy)
        except Problem as error:
            rejected.append({'line': line, **error.response()})
            continue
        versions[listing.key].append((line, row))
    ordered = []
    for identity, deliveries in sorted(versions.items()):
        ranked = sorted(deliveries, key=lambda record: (-record[1]['revision'], record[0]))
        _, nominated = ranked[0]
        verified_revision = nominated['revision']
        fresh = [(line, edition) for line, edition in ranked if edition['revision'] == verified_revision]
        if all(edition == nominated for _, edition in fresh):
            ordered.append(nominated)
            fresh = fresh[1:]
            for line, duplicate in fresh:
                rejected.append({'line': line, 'error': 'DUPLICATE_INTAKE_VERSION', 'key': identity})
        else:
            for line, disputed in fresh:
                rejected.append({'line': line, 'error': 'INCONSISTENT_INTAKE_VERSION', 'key': identity})
        for line, discarded in ranked:
            if discarded['revision'] != verified_revision:
                rejected.append({'line': line, 'error': 'VERSION_SUPERSEDED_IN_DELIVERY', 'key': identity})
    return ordered, sorted(rejected, key=lambda issue: issue['line'])
