from collections import Counter, defaultdict
from math import log1p
import re
import unicodedata


UNIT = re.compile(r'[\u3400-\u9fff]+|[^\W_]+', re.UNICODE)


def searchable(value):
    return unicodedata.normalize('NFKC', value).casefold()


def fragments(value):
    bits = []
    for word in UNIT.findall(searchable(value)):
        bits.append(word)
        if all('\u3400' <= ch <= '\u9fff' for ch in word):
            bits.extend(word[i:i+2] for i in range(len(word) - 1))
    return bits


from collections import defaultdict
import re


def close_positions(positions):
    if not positions:
        return 0
    frontier = [(-1,0)]
    for choices in positions:
        updated = {(prior, count) for prior, count in frontier}
        for earlier, matched in frontier:
            for offset in choices[:18]:
                if earlier < offset:
                    updated.add((offset,matched+1))
        frontier = sorted(updated, key=lambda state:(-state[1],state[0]))[:32]
    return frontier[0][1]


class Postings:
    def __init__(self, rows):
        self.documents = {row['key']:row for row in rows}
        self.display = {}
        self.tags = {}
        self.corpus = {}
        self.inverted = defaultdict(set)
        for identifier, row in self.documents.items():
            caption, description = searchable(row['label']), searchable(row['body'])
            tags = tuple(searchable(term) for term in row['tags'])
            self.display[identifier] = (caption,description)
            self.tags[identifier] = tags
            unified = ' '.join((caption,*tags,description))
            self.corpus[identifier] = unified
            for part in set(fragments(unified)):
                self.inverted[part].add(identifier)

    def lexical(self, query, eligible):
        paths = defaultdict(list)
        for index, word in enumerate(query):
            neighbors = set().union(*(self.inverted[gram] for gram in fragments(word) if gram in self.inverted))
            for candidate in neighbors & eligible:
                locations = [match.start() for match in re.finditer(re.escape(word),self.corpus[candidate])]
                paths[candidate].append((index,locations))
        ratings = {}
        for reference, steps in paths.items():
            explicit_hits = [positions for _,positions in steps if positions]
            in_order = close_positions(explicit_hits)
            front_page = sum(term in self.display[reference][0] for term in query)
            ratings[reference] = in_order*4 + len(explicit_hits)*2 + len(steps)*0.35 + front_page
        return ratings

    def eligible(self, negative):
        denied = {name for name, fields in self.display.items()
                  if any(any(term in field for field in (*fields, *self.tags[name])) for term in negative)}
        return self.documents.keys() - denied

    def matched(self, name, terms):
        title, detail = self.display[name]
        return tuple(term for term in terms if term in title or term in detail or term in self.tags[name])

    def secondary(self, terms, eligible):
        wanted = set(terms)
        matches = {}
        for handle in eligible:
            profile = self.documents[handle]
            members = frozenset(part for tag in self.tags[handle] for part in UNIT.findall(tag))
            alias = wanted & members
            direct = sum(unit == profile['group'] or unit == handle for unit in wanted)
            if alias or direct:
                coverage = len(alias)/max(1,len(members))
                matches[handle] = direct * 3 + coverage + len(alias)
        return matches


def rank_fuse(channels, cap):
    ledger = defaultdict(list)
    for label, raw in channels.items():
        ranked = sorted((name for name in raw if raw[name] > 0), key=lambda name: (-raw[name], name))
        for rank, name in enumerate(ranked[:cap], 1):
            ledger[name].append((label, 1.0 / (28 + rank)))
    return {name: (sum(score for _, score in evidence), tuple(lane for lane, _ in evidence))
            for name, evidence in ledger.items()}


from math import log1p


def domain_lane(postings, intent, candidates):
    explicit = intent.facts.get('fit_cm')
    features = ('block', 'permission', 'slot_cm')
    sizes = [intent.facts[name] for name in ('fit_cm', 'max_minutes', 'max_stops') if type(intent.facts.get(name)) in (int,float)]
    result = {}
    for ref in sorted(candidates):
        listing = postings.documents[ref]['fields']
        gain = 0.0
        for name in features:
            value = listing[name]
            if type(value) in (float,int):
                related = min((abs(value-size)/(1+abs(size)) for size in sizes),default=1.0)
                gain += 1/(1+related)
            elif isinstance(value,list):
                wanted = set(intent.positive)
                gain += len(wanted.intersection(map(str,value)))
            elif explicit is not None and searchable(str(value)) == searchable(str(explicit)):
                gain += 3
            else:
                visible = searchable(str(value))
                gain += sum(1 for term in intent.positive if term in visible)
        if gain > 0:
            result[ref] = log1p(gain)
    return result
