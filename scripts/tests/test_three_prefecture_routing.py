import unittest

from scripts.sync_municipality_master_2026 import decode_xml_document, parse_gml

from scripts.national_candidate_router import (
    classify_location,
    load_prefecture_index,
)


class ThreePrefectureRealDataRoutingTests(unittest.TestCase):
    def test_utf16_gml_is_decoded_and_parsed(self):
        xml = (
            '<?xml version="1.0" encoding="UTF-16"?>'
            '<root><feature><N03_001>鳥取県</N03_001>'
            '<N03_004>鳥取市</N03_004><N03_007>31201</N03_007>'
            '</feature></root>'
        ).encode("utf-16")
        decoded = decode_xml_document(xml)
        self.assertIn("鳥取県", decoded)
        records = parse_gml(xml)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["prefecture_name"], "鳥取県")

    def test_official_2026_gml_schema_tags_are_parsed(self):
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<ksj:Dataset xmlns:ksj="http://nlftp.mlit.go.jp/ksj/schemas/ksj-app">'
            '<gml:featureMember xmlns:gml="http://www.opengis.net/gml/3.2">'
            '<ksj:AdministrativeBoundary>'
            '<ksj:prefectureName>鳥取県</ksj:prefectureName>'
            '<ksj:municipalityName>鳥取市</ksj:municipalityName>'
            '<ksj:administrativeAreaCode>31201</ksj:administrativeAreaCode>'
            '</ksj:AdministrativeBoundary>'
            '</gml:featureMember></ksj:Dataset>'
        ).encode('utf-8')
        records = parse_gml(xml)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]['prefecture_name'], '鳥取県')
        self.assertEqual(records[0]['name'], '鳥取市')
        self.assertEqual(records[0]['code_5digit'], '31201')

    @classmethod
    def setUpClass(cls):
        cls.by_id, cls.by_name, cls.municipalities = load_prefecture_index()

    def assert_routes(self, prefecture_id, address, source_region=None):
        candidate = {
            "title": "新店舗オープンのお知らせ",
            "store_address": address,
            "source_region": source_region or "全国",
        }
        actual, confidence, reason = classify_location(
            candidate, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(actual, prefecture_id, reason)
        self.assertEqual(confidence, "high")
        self.assertTrue(reason)

    def test_yamaguchi_store_routes_by_store_address_not_source_region(self):
        self.assert_routes("yamaguchi", "山口県下関市竹崎町1丁目", "島根県")

    def test_shimane_store_routes_by_store_address_not_source_region(self):
        self.assert_routes("shimane", "島根県松江市朝日町", "山口県")

    def test_tottori_store_routes_by_store_address_not_source_region(self):
        self.assert_routes("tottori", "鳥取県鳥取市東品治町", "山口県")

    def test_missing_store_address_stays_unclassified(self):
        candidate = {
            "title": "新店舗オープンのお知らせ",
            "source_region": "島根県",
            "body_excerpt": "運営会社は山口県に本社があります。",
        }
        actual, confidence, _ = classify_location(
            candidate, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(actual, "")
        self.assertEqual(confidence, "unclassified")

    def test_conflicting_prefecture_addresses_stay_unclassified(self):
        candidate = {
            "title": "複数店舗のオープン情報",
            "store_address": "山口県下関市、島根県松江市",
        }
        actual, confidence, _ = classify_location(
            candidate, self.by_id, self.by_name, self.municipalities
        )
        self.assertEqual(actual, "")
        self.assertEqual(confidence, "unclassified")


if __name__ == "__main__":
    unittest.main()
