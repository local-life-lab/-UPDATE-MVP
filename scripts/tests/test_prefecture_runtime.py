import os
import unittest
from unittest.mock import patch

from prefecture_runtime import get_data_file, get_runtime_prefecture, get_publication_root
from prefecture_config import PrefectureConfigError


class PrefectureRuntimeTests(unittest.TestCase):
    def test_default_prefecture_keeps_legacy_paths(self):
        prefecture = {"id": "yamaguchi"}
        self.assertEqual(get_data_file("drafts.json", prefecture), __import__("pathlib").Path("data/drafts.json").resolve())

    def test_non_default_prefecture_uses_isolated_directory(self):
        prefecture = {"id": "shimane"}
        self.assertEqual(get_data_file("drafts.json", prefecture), __import__("pathlib").Path("data/regions/shimane/drafts.json").resolve())

    def test_path_traversal_filename_is_rejected(self):
        with self.assertRaises(ValueError):
            get_data_file("../published.json", {"id": "shimane"})

    def test_default_prefecture_publishes_to_legacy_root(self):
        prefecture = {"id": "yamaguchi", "public_path": ""}
        self.assertEqual(get_publication_root(prefecture), __import__("pathlib").Path(__file__).resolve().parents[2])

    def test_non_default_prefecture_uses_separate_public_root(self):
        prefecture = {"id": "shimane", "public_path": "shimane"}
        self.assertEqual(get_publication_root(prefecture), __import__("pathlib").Path(__file__).resolve().parents[2] / "shimane")

    def test_unsafe_public_path_is_rejected(self):
        with self.assertRaises(PrefectureConfigError):
            get_publication_root({"id": "shimane", "public_path": "../outside"})

    def test_shimane_can_start_collection_and_publication(self):
        with patch.dict(os.environ, {"PREFECTURE_ID": "shimane"}):
            prefecture = get_runtime_prefecture()
            self.assertEqual(prefecture["id"], "shimane")
            self.assertFalse(prefecture["review_only_mode"])
            self.assertTrue(prefecture["publication_enabled"])
            from prefecture_runtime import get_publication_prefecture
            self.assertEqual(get_publication_prefecture()["id"], "shimane")

    def test_publication_disabled_prefecture_cannot_publish(self):
        # The guard itself is unchanged: a prefecture whose config disables
        # publication is still refused, even though all 47 are now enabled.
        disabled_config = {
            "default_prefecture": "yamaguchi",
            "prefectures": {
                "yamaguchi": {"id": "yamaguchi", "enabled": True,
                              "collection_enabled": True,
                              "publication_enabled": True, "public_path": ""},
                "shimane": {"id": "shimane", "enabled": True,
                            "collection_enabled": True,
                            "publication_enabled": False,
                            "review_only_mode": True, "public_path": "shimane"},
            },
        }
        with patch.dict(os.environ, {"PREFECTURE_ID": "shimane"}):
            with patch("prefecture_runtime.load_config", return_value=disabled_config):
                self.assertEqual(get_runtime_prefecture()["id"], "shimane")
                with self.assertRaises(PrefectureConfigError):
                    from prefecture_runtime import get_publication_prefecture
                    get_publication_prefecture()

    def test_disabled_prefecture_cannot_start_collection(self):
        disabled_config = {
            "default_prefecture": "yamaguchi",
            "prefectures": {
                "yamaguchi": {"id": "yamaguchi", "enabled": True, "collection_enabled": True},
                "shimane": {"id": "shimane", "enabled": False, "collection_enabled": False},
            },
        }
        with patch.dict(os.environ, {"PREFECTURE_ID": "shimane"}):
            with patch("prefecture_runtime.load_config", return_value=disabled_config):
                with self.assertRaises(PrefectureConfigError):
                    get_runtime_prefecture()

    def test_unknown_prefecture_is_rejected(self):
        with patch.dict(os.environ, {"PREFECTURE_ID": "unknown"}):
            with self.assertRaises(PrefectureConfigError):
                get_runtime_prefecture()


if __name__ == "__main__":
    unittest.main()
