import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from scripts.national_review_queue import build_queue, render_markdown


def candidate(title, industry, decision="needs_approval", missing=1,
              event="2027-01-10"):
    checks = {"store_name": True, "municipality": True, "published_date": True,
              "event_date": True, "business_status": True, "source_url": True}
    for key in list(checks)[:missing]:
        checks[key] = False
    return {
        "title": title, "industry": industry,
        "publication_decision": decision,
        "prefecture_id": "shimane", "prefecture_name": "島根県",
        "source_name": "地域メディア", "url": "https://example.jp/news",
        "official_source": False,
        "publication_gate_reasons": ["official_source_not_verified"],
        "six_item_checks": checks,
        "six_item_values": {
            "store_name": "青空カフェ", "municipality": "松江市",
            "published_date": "2026-12-30", "event_date": event,
            "business_status": "開店予定", "source_url": "https://example.jp/news",
        },
    }


class NationalReviewQueueTests(unittest.TestCase):
    def test_cafe_with_few_missing_items_comes_first(self):
        with tempfile.TemporaryDirectory() as temp:
            inbox = Path(temp)
            rows = [
                candidate("小売店オープン", "小売", missing=3),
                candidate("カフェオープン", "カフェ", missing=0),
                candidate("自動公開対象", "カフェ", decision="auto_publish_ready"),
            ]
            (inbox / "shimane.json").write_text(
                json.dumps({"candidates": rows}, ensure_ascii=False), encoding="utf-8")
            report = build_queue(inbox, today=date(2026, 12, 31))
            self.assertEqual(report["counts"]["needs_approval"], 2)
            self.assertEqual(report["counts"]["auto_publish_ready"], 1)
            self.assertEqual(report["queue"][0]["title"], "カフェオープン")
            markdown = render_markdown(report)
            self.assertIn("公式情報の裏付けなし", markdown)
            self.assertIn("青空カフェ 島根県 松江市 公式 オープン", markdown)


if __name__ == "__main__":
    unittest.main()
