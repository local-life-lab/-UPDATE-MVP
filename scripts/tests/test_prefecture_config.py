import json
import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from prefecture_config import (
    PrefectureConfigError,
    get_default_prefecture,
    load_config,
)


class PrefectureConfigTests(unittest.TestCase):
    def test_yamaguchi_remains_the_only_enabled_prefecture(self):
        config = load_config()
        self.assertEqual(config["default_prefecture"], "yamaguchi")
        self.assertTrue(config["prefectures"]["yamaguchi"]["enabled"])
        self.assertTrue(config["prefectures"]["yamaguchi"]["collection_enabled"])
        self.assertEqual(get_default_prefecture()["name"], "山口県")

    def test_shimane_is_configured_but_collection_is_disabled(self):
        shimane = load_config()["prefectures"]["shimane"]
        self.assertEqual(shimane["code"], "32")
        self.assertFalse(shimane["enabled"])
        self.assertFalse(shimane["collection_enabled"])
        self.assertIn("松江市", shimane["municipalities"])
        self.assertIn("隠岐の島町", shimane["municipalities"])

    def test_unknown_default_prefecture_is_rejected(self):
        config = load_config()
        config["default_prefecture"] = "tottori"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(PrefectureConfigError):
                load_config(path)

    def test_disabled_prefecture_cannot_collect(self):
        config = load_config()
        config["prefectures"]["shimane"]["collection_enabled"] = True
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(PrefectureConfigError):
                load_config(path)

    def test_second_enabled_prefecture_is_rejected_until_rollout(self):
        config = load_config()
        config["prefectures"]["shimane"]["enabled"] = True
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(PrefectureConfigError):
                load_config(path)


if __name__ == "__main__":
    unittest.main()
