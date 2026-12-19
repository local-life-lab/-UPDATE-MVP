import unittest
from scripts.store_candidate_splitter import split_multi_store_candidate


class StoreCandidateSplitterTests(unittest.TestCase):
    def setUp(self):
        self.by_id = {"shimane": {"id": "shimane", "name": "島根県"},
                      "tottori": {"id": "tottori", "name": "鳥取県"}}
        self.municipalities = {"松江市": ["shimane"], "鳥取市": ["tottori"]}

    def test_split_two_stores_and_keep_separate_urls_keys(self):
        candidate = {"title": "県内2店舗がオープン", "url": "https://example.jp/multi",
                     "body_excerpt": "「青空カフェ」は島根県松江市朝日町1-1に開店しました。"
                                    "「月灯り書店」は鳥取県鳥取市今町2-2に開店しました。"}
        rows = split_multi_store_candidate(candidate, self.by_id, self.municipalities)
        self.assertEqual(len(rows), 2)
        self.assertEqual({r["store_name"] for r in rows}, {"青空カフェ", "月灯り書店"})
        self.assertEqual({r["address"] for r in rows},
                         {"島根県松江市朝日町1-1", "鳥取県鳥取市今町2-2"})
        self.assertTrue(all(r["parent_url"] == candidate["url"] for r in rows))

    def test_structured_store_records(self):
        candidate = {"title": "複数店", "url": "https://example.jp/list",
                     "store_records": [{"name": "店舗A", "address": "島根県松江市朝日町1-1"},
                                       {"name": "店舗B", "address": "鳥取県鳥取市今町2-2"}]}
        rows = split_multi_store_candidate(candidate, self.by_id, self.municipalities)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["address"], "島根県松江市朝日町1-1")

    def test_ambiguous_text_is_left_intact(self):
        candidate = {"title": "複数店", "url": "https://example.jp/amb",
                     "body_excerpt": "「店舗A」と「店舗B」がオープン。所在地は島根県松江市です。"}
        self.assertEqual(split_multi_store_candidate(candidate, self.by_id, self.municipalities),
                         [candidate])

    def test_article_body_excerpt_is_used_for_multi_store_split(self):
        candidate = {"title": "2店舗が開店", "url": "https://example.jp/article-body",
                     "description": "新店舗2店がオープンします。",
                     "article_body_excerpt": "「青空カフェ」は島根県松江市朝日町1-1に開店しました。"
                                            "「月灯り書店」は鳥取県鳥取市今町2-2に開店しました。"}
        rows = split_multi_store_candidate(candidate, self.by_id, self.municipalities)
        self.assertEqual(len(rows), 2)
        self.assertEqual({row["store_name"] for row in rows}, {"青空カフェ", "月灯り書店"})

    def test_single_store_is_not_split(self):
        candidate = {"title": "新店", "url": "https://example.jp/one",
                     "body_excerpt": "「青空カフェ」は島根県松江市朝日町1-1に開店しました。"}
        self.assertEqual(split_multi_store_candidate(candidate, self.by_id, self.municipalities),
                         [candidate])


if __name__ == "__main__":
    unittest.main()
