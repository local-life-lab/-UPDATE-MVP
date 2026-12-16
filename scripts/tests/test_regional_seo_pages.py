import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'build_seo_pages.py'
spec = importlib.util.spec_from_file_location('build_seo_pages', SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class RegionalSeoPageTests(unittest.TestCase):
    def article(self, title, municipality='松江市'):
        return {'id': 'test-' + str(abs(hash(title))), 'title': title, 'category': ['新店・開店'], 'business_status': '営業中', 'status': '公開済み', 'approved_at': '2026-12-01T00:00:00Z', 'review_flags': [], 'event_date': '2026-12-01', 'published_date': '2026-11-20', 'source_url': 'https://official.example/news', 'source_name': '公式', 'municipality': municipality, 'body': '公式発表に基づく店舗情報です。'}

    def test_shimane_area_page_uses_shimane_slug_and_shared_brand(self):
        records = [self.article('松江の店舗' + str(i)) for i in range(3)]
        page = module.build_area_page('松江市', records)
        self.assertIn('/areas/shimane-matsue.html', page)
        self.assertIn('ローカルマップ', page)
        self.assertIn('class="brand-mark">LM<span>.</span>', page)
        self.assertNotIn('島根ローカルUPDATE', page)
        self.assertNotIn('山口ローカルUPDATE', page)

    def test_yamaguchi_area_page_uses_shared_brand(self):
        records = [self.article('山口の店舗' + str(i), '山口市') for i in range(3)]
        page = module.build_area_page('山口市', records)
        self.assertIn('ローカルマップ', page)
        self.assertIn('class="brand-mark">LM<span>.</span>', page)
        self.assertNotIn('山口ローカルUPDATE', page)

    def test_area_page_requires_three_articles(self):
        records = [self.article('店舗1'), self.article('店舗2')]
        self.assertIsNone(module.build_area_page('松江市', records))

if __name__ == '__main__':
    unittest.main()
