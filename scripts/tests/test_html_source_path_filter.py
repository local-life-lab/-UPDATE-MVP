import unittest


class HtmlSourcePathFilterTests(unittest.TestCase):
    def is_listing_path(self, path):
        segments = {segment.lower() for segment in path.split("/") if segment}
        return bool(segments.intersection({"category", "tag", "page"})) or path in {"/", ""}

    def test_excludes_nested_tag_listing_path(self):
        self.assertTrue(self.is_listing_path("/articles/tag/s/open-close"))

    def test_keeps_individual_article_path(self):
        self.assertFalse(self.is_listing_path("/e-yama/articles/107679"))

    def test_excludes_category_and_pagination(self):
        for path in ("/category/yamaguchi", "/tag/open", "/page/2"):
            with self.subTest(path=path):
                self.assertTrue(self.is_listing_path(path))


if __name__ == "__main__":
    unittest.main()
