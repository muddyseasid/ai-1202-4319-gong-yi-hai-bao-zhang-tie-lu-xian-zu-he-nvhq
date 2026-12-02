from dataclasses import dataclass, field
from typing import Mapping

from ..primitives import Problem, integer, real, text, words


@dataclass(frozen=True)
class Decision:
    hit: object
    eligible: bool
    reason: str
    value: float = 0.0
    details: Mapping = field(default_factory=dict)

    def alternatives(self):
        return self.hit.row['key'], self.reason


def allow(hit, reason, value, **evidence):
    return Decision(hit, True, reason, value, evidence)


def refuse(hit, reason, **evidence):
    return Decision(hit, False, reason, 0.0, evidence)


@dataclass(frozen=True)
class PosterIntent:
    fit_cm: int
    authorization: str
    max_minutes: int
    max_stops: int
    essential: tuple[str, ...]

    @classmethod
    def read(cls, values):
        supported = {'authorization', 'essential', 'fit_cm', 'locale', 'max_minutes', 'max_stops'}
        unknown = sorted(values.keys() - supported)
        if unknown:
            raise Problem('UNKNOWN_QUERY_FACT', unknown[0])
        parsed = cls(
            fit_cm=integer(values.get('fit_cm'), 'fit_cm', 1, 400),
            authorization=text(values.get('authorization'), 'authorization'),
            max_minutes=integer(values.get('max_minutes'), 'max_minutes', 1, 240),
            max_stops=integer(values.get('max_stops'), 'max_stops', 1, 10),
            essential=words(values.get('essential'), 'essential'),
        )
        return parsed
