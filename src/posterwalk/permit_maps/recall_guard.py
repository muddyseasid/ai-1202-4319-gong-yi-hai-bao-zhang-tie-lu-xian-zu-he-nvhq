"""词典发布前的召回护栏。

运营整批更新词典时，单纯通过版号比较并不能保证线上问法仍然可用。这里在生成
新快照之前，用与在线检索同构的倒排索引回答两个问题：

1. 每条新释义（或撞词后的新释义）的 target，在新版业务目录里是否仍有可贴栏位；
2. 整批替换后，旧词典每个有效 target 在新版目录里是否还能完整召回。

“可贴栏位”要求 target 的每个词项都能在该栏位的可检索文本（标题/正文/标签）中
命中，避免只靠某个共用词（例如“社区/海报”）就把指向新概念的改写误判成可贴。

记录撤回属于正常业务下架，已在发布影响 ``removed_boards`` 中体现，不作为词典
召回回归；护栏只保证“仍在册的栏位里，旧 target 还有完整覆盖落点”。

任一护栏失败都抛出 :class:`Problem`，由发布事务回滚，线上头版号与旧词典保持不变。
"""
from dataclasses import dataclass

from ..poster_intent.rewrite import tokens
from ..primitives import Problem
from ..walk_postings.postings import Postings


@dataclass(frozen=True)
class GuardReport:
    checked_targets: tuple[str, ...]
    postable: dict
    collisions: tuple[str, ...]
    regression_lost: dict

    def payload(self):
        return {
            'checked_targets': list(self.checked_targets),
            'postable_targets': dict(sorted(self.postable.items())),
            'rewritten_surfaces': list(self.collisions),
            'regression_lost': {term: sorted(lost) for term, lost in sorted(self.regression_lost.items())},
        }


def _surface_index(aliases):
    """词面 -> 该词面当前指向的全部 target。"""
    surfaces = {}
    for entry in aliases:
        surfaces.setdefault(entry['term'], set()).add(entry['target'])
    return surfaces


def _target_terms(target):
    """target 归一化后用于倒排匹配的词项，与查询理解保持同一套分词。"""
    return tuple(term for term in tokens(target) if term)


def _covering_boards(terms, postings, eligible):
    """target 完整覆盖的栏位：每个词项都出现在该栏位的可检索文本中。

    ``Postings.corpus`` 已由标题、标签与正文拼接而成，因此直接在其中做子串判定，
    与在线倒排使用同一份可检索文本，不另造匹配口径。
    """
    if not terms:
        return frozenset()
    covered = set(eligible)
    for term in terms:
        hit_here = {name for name in eligible if term in postings.corpus[name]}
        covered &= hit_here
        if not covered:
            break
    return frozenset(covered)


def guard_dictionary(previous_rows, previous_aliases, next_rows, next_aliases, *,
                     allow_unpostable=False):
    """对拟发布的词典做召回回归，返回护栏报告；失败时抛 ``Problem``。

    ``previous_*`` 是当前在线版本，``next_*`` 是本次发布后的候选版本。
    """
    postings = Postings(list(next_rows.values()))
    # 发布护栏面向全量业务目录，不携带读者级屏蔽：判断的是“目录里是否存在可贴栏位”。
    eligible = frozenset(next_rows.keys())

    prior_surfaces = _surface_index(previous_aliases)

    postable = {}
    collisions = []
    for entry in next_aliases:
        term, target = entry['term'], entry['target']
        terms = _target_terms(target)
        matched = _covering_boards(terms, postings, eligible)
        postable[target] = sorted(matched)
        old_targets = prior_surfaces.get(term)
        # 撞词：同一词面在新旧版指向不同 target，且新 target 在新版目录无处可贴。
        if old_targets is not None and target not in old_targets and not matched:
            collisions.append(term)

    unpostable = sorted(target for target, boards in postable.items() if not boards)

    # 诉求4：整批更新后，旧 target 在新版在册栏位里仍须能完整召回。
    regression_lost = {}
    prior_index = Postings(list(previous_rows.values()))
    prior_eligible = frozenset(previous_rows.keys())
    for old_entry in previous_aliases:
        terms = _target_terms(old_entry['target'])
        before = _covering_boards(terms, prior_index, prior_eligible)
        if not before:
            continue
        after = _covering_boards(terms, postings, eligible)
        if not after:
            regression_lost[old_entry['term']] = old_entry['target']

    report = GuardReport(
        checked_targets=tuple(sorted(postable)),
        postable=postable,
        collisions=tuple(sorted(collisions)),
        regression_lost=regression_lost,
    )

    if allow_unpostable:
        return report

    if collisions:
        raise Problem('DICTIONARY_REWRITE_UNPOSTABLE', 'aliases', 409)
    if unpostable:
        raise Problem('DICTIONARY_TARGET_UNPOSTABLE', 'aliases', 409)
    if regression_lost:
        raise Problem('DICTIONARY_RECALL_REGRESSION', 'aliases', 409)
    return report
