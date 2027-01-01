import json
import tempfile
import unittest
from pathlib import Path

from scripts.publish_national_ready import publish_ready
from scripts.tests.test_national_publication_gate import official_cafe

ROOT = Path(__file__).resolve().parents[2]


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


class PublishNationalReadyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        catalog = json.loads((ROOT / "data" / "prefecture_catalog.json").read_text())
        config = json.loads((ROOT / "data" / "prefecture_config.json").read_text())
        write_json(self.root / "data" / "prefecture_catalog.json", catalog)
        write_json(self.root / "data" / "prefecture_config.json", config)
        self.inbox = self.root / "inbox"

    def tearDown(self):
        self.temp.cleanup()

    def test_activated_yamaguchi_publishes_ready_candidate_once(self):
        candidate = official_cafe(
            title="カフェ「青空カフェ」が2027年1月10日にオープン",
            body_excerpt="青空カフェは山口県山口市中心商店街1-1に2027年1月10日オープンします。",
            prefecture_id="yamaguchi", prefecture_name="山口県",
        )
        write_json(self.inbox / "yamaguchi.json", {"candidates": [candidate]})
        report = publish_ready(self.inbox, self.root, now="2026-12-31T10:00:00+09:00")
        self.assertEqual(report["published_count"], 1)
        published = json.loads((self.root / "data" / "published.json").read_text())
        self.assertEqual(published["articles"][0]["municipality"], "山口市")
        self.assertEqual(published["articles"][0]["approval_type"],
                         "auto_six_item_official")
        again = publish_ready(self.inbox, self.root, now="2026-12-31T11:00:00+09:00")
        self.assertEqual(again["published_count"], 0)

    def test_non_activated_prefecture_is_not_published(self):
        # All 47 prefectures are activated in the real config, so simulate a
        # deactivated prefecture in the temp copy: the activation guard must
        # still keep even a six-item-ready candidate unpublished.
        config = json.loads((self.root / "data" / "prefecture_config.json").read_text())
        config["prefectures"]["shimane"]["publication_enabled"] = False
        config["prefectures"]["shimane"]["review_only_mode"] = True
        write_json(self.root / "data" / "prefecture_config.json", config)
        write_json(self.inbox / "shimane.json", {"candidates": [official_cafe()]})
        report = publish_ready(self.inbox, self.root, now="2026-12-31T10:00:00+09:00")
        self.assertEqual(report["published_count"], 0)
        self.assertEqual(report["skipped_not_activated_count"], 1)
        self.assertFalse(
            (self.root / "data" / "regions" / "shimane" / "published.json").exists()
        )

    def test_activated_shimane_publishes_ready_candidate(self):
        write_json(self.inbox / "shimane.json", {"candidates": [official_cafe()]})
        report = publish_ready(self.inbox, self.root, now="2027-01-01T10:00:00+09:00")
        self.assertEqual(report["published_count"], 1)
        published = json.loads(
            (self.root / "data" / "regions" / "shimane" / "published.json").read_text())
        self.assertEqual(published["articles"][0]["prefecture_id"], "shimane")
        self.assertEqual(published["articles"][0]["approval_type"],
                         "auto_six_item_official")

    def test_forged_ready_label_is_rechecked(self):
        candidate = official_cafe(
            prefecture_id="yamaguchi", prefecture_name="山口県",
            url="https://example-media.jp/news/1",
            publication_decision="auto_publish_ready",
            body_excerpt="青空カフェは山口県山口市中心商店街1-1に2027年1月10日オープンします。",
        )
        write_json(self.inbox / "yamaguchi.json", {"candidates": [candidate]})
        report = publish_ready(self.inbox, self.root, now="2026-12-31T10:00:00+09:00")
        self.assertEqual(report["published_count"], 0)
        self.assertEqual(report["skipped_not_ready_count"], 1)


if __name__ == "__main__":
    unittest.main()
