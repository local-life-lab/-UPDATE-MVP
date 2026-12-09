import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("build_seo_pages", ROOT / "build_seo_pages.py")
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


class ClosedStatusFreshnessTests(unittest.TestCase):
    def test_past_closure_date_is_not_misreported_as_confirmed_closed(self):
        article = {"business_status": "閉店予定", "event_date": "2026-11-30"}
        self.assertEqual(
            module.display_status(article, today="2026-12-09"),
            "閉店予定日経過・事後確認中",
        )
        self.assertEqual(article["business_status"], "閉店予定")

    def test_future_closure_date_remains_planned(self):
        article = {"business_status": "閉店予定", "event_date": "2026-12-30"}
        self.assertEqual(module.display_status(article, today="2026-12-09"), "閉店予定")

    def test_missing_event_date_does_not_infer_completion(self):
        article = {"business_status": "閉店予定", "event_date": ""}
        self.assertEqual(module.display_status(article, today="2026-12-09"), "閉店予定")

    def test_other_statuses_are_unchanged(self):
        article = {"business_status": "営業中", "event_date": "2026-11-30"}
        self.assertEqual(module.display_status(article, today="2026-12-09"), "営業中")


if __name__ == "__main__":
    unittest.main()
