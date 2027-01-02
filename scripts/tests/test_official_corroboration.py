import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from official_corroboration import apply_corroboration, corroborate_candidate


def candidate(text_kind="店舗・企業公式サイト候補"):
    return {
        "six_item_values": {"store_name": "カフェ青空", "event_date": "2027-01-10",
                            "business_status": "開店予定"},
        "official_link_candidates": [
            {"url": "https://cafe-aozora.example.jp/news", "kind": text_kind}],
    }


class OfficialCorroborationTests(unittest.TestCase):
    def test_full_match_corroborates(self):
        fetcher = lambda url: {"excerpt": "カフェ青空は2027年1月10日にグランドオープンします"}
        updated, url = apply_corroboration(candidate(), fetcher)
        self.assertEqual(url, "https://cafe-aozora.example.jp/news")
        self.assertTrue(updated["official_source_verified"])

    def test_missing_date_does_not_corroborate(self):
        fetcher = lambda url: {"excerpt": "カフェ青空がオープンします"}
        self.assertEqual(corroborate_candidate(candidate(), fetcher), "")

    def test_social_link_is_not_fetched(self):
        calls = []
        fetcher = lambda url: calls.append(url) or {"excerpt": "カフェ青空 2027年1月10日 オープン"}
        self.assertEqual(
            corroborate_candidate(candidate("公式SNS候補（Instagram）"), fetcher), "")
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
