from posterwalk.permit_maps.recall_guard import guard_dictionary
from posterwalk.permit_maps.service import head
from posterwalk.primitives import Problem
from tests import Workspace


class TestDictionaryRecallGuard(Workspace):
    def _rows(self):
        with self.desk.store.transaction() as tx:
            return dict(head(tx).rows)

    def test_unpostable_new_alias_is_rejected_and_head_unchanged(self):
        # 诉求2/3：新叫法或撞词改写指向目录中不存在的概念时，拒绝发布并保留旧版。
        self.install_catalog()
        before = self.desk.inspect()["edition"]
        bad = [{"term": "社区贴报", "target": "火星 驿站", "priority": 9}]
        with self.assertRaisesRegex(Problem, "DICTIONARY_REWRITE_UNPOSTABLE"):
            self.desk.release({"expected": before, "aliases": bad, "at": self.at + 10})
        # 头版号不动，线上仍按旧词典规划。
        self.assertEqual(self.desk.inspect()["edition"], before)
        answer = self.desk.lookup(self.case["normal"], self.reader)
        self.assertIn("desk-a", [r["key"] for r in answer["rows"]])

    def test_brand_new_postable_alias_is_accepted(self):
        # 诉求2：不撞旧词、target 在目录里有完整覆盖栏位的新叫法可以发布并召回。
        self.install_catalog()
        fresh = list(self.case["aliases"]) + [
            {"term": "菜场便民贴", "target": "社区 海报", "priority": 3}
        ]
        report = self.desk.release({"expected": 1, "aliases": fresh, "at": self.at + 10})
        self.assertEqual(report["edition"], 2)
        self.assertIn("recall_guard", report)
        found = self.desk.lookup(
            {**self.case["normal"], "request": "fresh", "query": "找 菜场便民贴"}, self.reader
        )
        self.assertTrue(found["rows"])

    def test_partial_overlap_does_not_count_as_postable(self):
        # 全新词面的 target 多了一个目录里完全不存在的词项时，不能靠共用词蒙混过关。
        self.install_catalog()
        rows = self._rows()
        aliases = [{"term": "幻影叫法", "target": "社区 海报 幻影专栏", "priority": 9}]
        with self.assertRaisesRegex(Problem, "DICTIONARY_TARGET_UNPOSTABLE"):
            guard_dictionary(rows, self.case["aliases"], rows, aliases)

    def test_collision_rewrite_to_unpostable_target_uses_rewrite_code(self):
        # 撞词（词面已存在且 target 变化）且无落点时，优先报更具体的改写错误码。
        self.install_catalog()
        rows = self._rows()
        aliases = [{"term": "社区贴报", "target": "社区 海报 幻影专栏", "priority": 9}]
        with self.assertRaisesRegex(Problem, "DICTIONARY_REWRITE_UNPOSTABLE"):
            guard_dictionary(rows, self.case["aliases"], rows, aliases)

    def test_batch_replace_keeping_old_target_passes(self):
        # 诉求4：整批替换但保留旧 target 兜底，旧问法唯一可贴栏位仍在，允许发布。
        self.install_catalog()
        batch = [
            {"term": "社区贴报", "target": "社区 海报", "priority": 5},
            {"term": "全新规范叫法", "target": "社区 海报", "priority": 2},
        ]
        report = self.desk.release({"expected": 1, "aliases": batch, "at": self.at + 10})
        self.assertEqual(report["edition"], 2)
        old = self.desk.lookup(
            {**self.case["normal"], "request": "old", "at": self.at + 10}, self.reader
        )
        self.assertIn("desk-b", [r["key"] for r in old["rows"]])

    def test_batch_replace_dropping_old_target_is_recall_regression(self):
        # 诉求4：整批更新把旧 target 改写到无落点概念，旧问法召回失效，必须拒绝。
        # 保留同一词面但 target 无处可贴：撞词码与回归码都会命中，断言回归被检测到。
        self.install_catalog()
        rows = self._rows()
        dropped = [{"term": "社区贴报", "target": "火星 驿站", "priority": 5}]
        with self.assertRaisesRegex(Problem, "DICTIONARY_RECALL_REGRESSION|DICTIONARY_REWRITE_UNPOSTABLE"):
            guard_dictionary(rows, self.case["aliases"], rows, dropped)

    def test_pure_recall_regression_when_old_target_loses_all_boards(self):
        # 纯回归：新叫法本身可贴，但旧 target 在新版目录里再无完整覆盖栏位。
        self.install_catalog()
        rows = self._rows()
        # 新版目录剔除所有含“海报”的栏位，使旧 target“社区 海报”失去全部落点，
        # 同时新 target 指向仍在册的 work-notice 标签。
        shrunk = {k: v for k, v in rows.items() if "海报" not in " ".join(v["tags"])}
        next_aliases = [
            {"term": "社区贴报", "target": "register-bridge", "priority": 5},
        ]
        with self.assertRaisesRegex(Problem, "DICTIONARY_RECALL_REGRESSION"):
            guard_dictionary(rows, self.case["aliases"], shrunk, next_aliases)

    def test_record_withdrawal_is_not_flagged_as_dictionary_regression(self):
        # 撤回记录属于正常业务下架（体现在 impact.removed_boards），不应误判为词典回归。
        self.install_catalog()
        staged = self.desk.stage(self.case["delta"])
        report = self.desk.release(
            {"expected": 1, "batch": staged["batch"], "aliases": self.case["aliases_next"],
             "at": self.at + 20}
        )
        self.assertEqual(report["edition"], 2)
        self.assertIn("archived-proof", report["impact"]["removed_boards"])

    def test_allow_unpostable_escape_hatch_reports_instead_of_raising(self):
        # 运营显式承担风险时，可通过开关跳过拦截，但护栏仍返回诊断报告。
        self.install_catalog()
        rows = self._rows()
        bad = [{"term": "社区贴报", "target": "火星 驿站", "priority": 9}]
        report = guard_dictionary(rows, self.case["aliases"], rows, bad, allow_unpostable=True)
        self.assertEqual(report.collisions, ("社区贴报",))
        self.assertEqual(report.postable["火星 驿站"], [])
