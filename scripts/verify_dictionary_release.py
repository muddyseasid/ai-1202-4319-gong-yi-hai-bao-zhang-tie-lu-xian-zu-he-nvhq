"""端到端核对：运营更新公益贴报词典（aliases）时的六条业务诉求。

脚本只依赖 src/posterwalk，使用独立临时台账，不触碰线上数据。
每条诉求都用真实发布/查询链路验证，并打印 PASS/FAIL 与证据。

运行：PYTHONPATH=src python3 -I scripts/verify_dictionary_release.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from posterwalk.desk import Desk, principal  # noqa: E402
from posterwalk.domain import sample_document  # noqa: E402
from posterwalk.primitives import Problem  # noqa: E402

AT = 1796176800
results = []


def check(name, ok, evidence):
    results.append((name, ok, evidence))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}")
    print(f"        证据: {evidence}")


def keys(answer):
    return [row["key"] for row in answer["rows"]]


def main():
    case = sample_document()
    workdir = tempfile.TemporaryDirectory()
    db = Path(workdir.name) / "verify.sqlite3"
    desk = Desk(db)
    reader = principal("reader", "verify-reader")

    # 初始版（edition=1）：旧词典 社区贴报 -> 社区 海报
    staged = desk.stage(case["feed"])
    first = desk.release(
        {"batch": staged["batch"], "expected": 0, "aliases": case["aliases"], "at": AT}
    )
    check(
        "诉求1 发布结果以实际生效版号为准",
        first["edition"] == 1 and desk.inspect()["edition"] == 1,
        f"发布返回 edition={first['edition']}，在线头版号={desk.inspect()['edition']}",
    )

    baseline = desk.lookup(case["normal"], reader)
    check(
        "基线：旧问法在旧版能召回宣传栏",
        "desk-a" in keys(baseline),
        f"旧问法命中={keys(baseline)}，effective={baseline['query']['effective']!r}",
    )

    # ---- 诉求2：不撞旧词的新叫法尽快可搜，发布后能召回对应宣传栏 ----
    fresh_aliases = list(case["aliases"]) + [
        {"term": "菜场便民贴", "target": "社区 海报", "priority": 3}
    ]
    fresh_release = desk.release(
        {"expected": 1, "aliases": fresh_aliases, "at": AT + 60}
    )
    fresh_answer = desk.lookup(
        {**case["normal"], "request": "fresh-term", "query": "找 菜场便民贴"}, reader
    )
    check(
        "诉求2 不撞旧词的新叫法发布后可召回对应宣传栏",
        fresh_release["edition"] == 2
        and "recall_guard" in fresh_release
        and bool(fresh_answer["rows"]),
        f"新版号={fresh_release['edition']}，护栏报告={fresh_release['recall_guard']['postable_targets']}，"
        f"新叫法命中={keys(fresh_answer)}",
    )

    # ---- 诉求3：撞词改写发新版还是留旧释义，取决于实际能贴到哪 ----
    # 3a 把同一词面改写到当前目录完全不存在的概念 => 护栏拒绝，版号不动、旧释义保留。
    ghost = [{"term": "社区贴报", "target": "火星 驿站", "priority": 9}]
    before_ghost = desk.inspect()["edition"]
    blocked = None
    try:
        desk.release({"expected": before_ghost, "aliases": ghost, "at": AT + 90})
    except Problem as exc:
        blocked = exc.code
    after_ghost = desk.lookup(
        {**case["normal"], "request": "after-ghost", "at": AT + 90}, reader
    )
    check(
        "诉求3a 撞词改写无处可贴时拒绝发布并保留旧释义",
        blocked == "DICTIONARY_REWRITE_UNPOSTABLE"
        and desk.inspect()["edition"] == before_ghost
        and "desk-a" in keys(after_ghost),
        f"拒绝码={blocked}，版号未变={desk.inspect()['edition']}，"
        f"旧问法仍命中={keys(after_ghost)}",
    )

    # 3b 目标栏位（含“复核”标签的 desk-a 修订2）就位后，撞词新释义可贴 => 允许发新版。
    delta = desk.stage(case["delta"])
    landed_release = desk.release(
        {
            "batch": delta["batch"],
            "expected": desk.inspect()["edition"],
            "aliases": case["aliases_next"],
            "at": AT + 120,
        }
    )
    landed = desk.lookup(
        {**case["normal"], "request": "after-delta", "at": AT + 120}, reader
    )
    check(
        "诉求3b 目标栏位就位后发新版，新释义可贴到复核栏位",
        landed_release["edition"] == desk.inspect()["edition"]
        and "复核" in landed["query"]["effective"]
        and any(row["key"] == "desk-a" for row in landed["rows"]),
        f"版号={landed_release['edition']}，effective={landed['query']['effective']!r}，"
        f"命中={keys(landed)}",
    )

    # ---- 诉求4：整批更新后，旧问法原本唯一可贴的栏位仍找得到 ----
    old_target_key = "desk-b"  # 菜场二号栏：market 街区的可贴栏位
    batch_aliases = [
        {"term": "社区贴报", "target": "社区 海报", "priority": 5},  # 保留旧释义兜底
        {"term": "全新规范叫法", "target": "社区 海报", "priority": 2},
    ]
    head_before_batch = desk.inspect()["edition"]
    batch_release = desk.release(
        {"expected": head_before_batch, "aliases": batch_aliases, "at": AT + 150}
    )
    old_question = desk.lookup(
        {**case["normal"], "request": "old-question", "at": AT + 150}, reader
    )
    check(
        "诉求4 整批更新后旧问法唯一可贴栏位仍可召回",
        batch_release["edition"] == desk.inspect()["edition"]
        and old_target_key in keys(old_question)
        and old_question["versions"]["terms"] == desk.inspect()["edition"],
        f"新版号={desk.inspect()['edition']}，旧问法命中={keys(old_question)}，"
        f"含唯一栏位 {old_target_key}={old_target_key in keys(old_question)}，"
        f"versions={old_question['versions']}",
    )

    # 4b 整批更新若让旧 target 失去全部落点 => 召回回归，拒绝发布。
    regression_aliases = [
        {"term": "社区贴报", "target": "火星 驿站", "priority": 5},
    ]
    regression_code = None
    edition_before_regression = desk.inspect()["edition"]
    try:
        desk.release(
            {"expected": edition_before_regression, "aliases": regression_aliases, "at": AT + 160}
        )
    except Problem as exc:
        regression_code = exc.code
    check(
        "诉求4b 整批更新导致旧问法召回失效时拒绝并保留旧版",
        regression_code in ("DICTIONARY_RECALL_REGRESSION", "DICTIONARY_REWRITE_UNPOSTABLE")
        and desk.inspect()["edition"] == edition_before_regression,
        f"拒绝码={regression_code}，版号未变={desk.inspect()['edition']}",
    )

    # ---- 诉求5：发布失败必须保留旧版，线上继续用旧词典 ----
    expected_now = desk.inspect()["edition"]
    raised = None
    try:
        desk.release(
            {"expected": expected_now - 1, "aliases": case["aliases"], "at": AT + 180}
        )
    except Problem as exc:
        raised = exc.code
    after_failed = desk.inspect()
    still_old = desk.lookup(
        {**case["normal"], "request": "after-failed-publish", "at": AT + 180}, reader
    )
    check(
        "诉求5 发布失败保留旧版，线上继续用旧词典",
        raised == "EDITION_ADVANCED"
        and after_failed["edition"] == expected_now
        and after_failed["dictionary_entries"]
        and bool(still_old["rows"]),
        f"失败码={raised}，版号未变={after_failed['edition']}，"
        f"词典条目数={after_failed['dictionary_entries']}，旧词典查询命中={keys(still_old)}",
    )

    # ---- 汇总 ----
    passed = sum(1 for _, ok, _ in results if ok)
    print("\n" + "=" * 60)
    print(f"合计 {passed}/{len(results)} 条诉求通过")
    print("=" * 60)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
