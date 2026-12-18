import unittest
from scripts.sync_municipality_master_2026 import parse_gml


class MunicipalityMaster2026ParserTests(unittest.TestCase):
    def test_parses_municipality_and_designated_ward_with_five_digit_code(self):
        xml = """<?xml version='1.0' encoding='UTF-8'?>
        <root xmlns='urn:test'>
          <feature>
            <N03_001>島根県</N03_001><N03_004>松江市</N03_004>
            <N03_005></N03_005><N03_007>32201</N03_007>
          </feature>
          <feature>
            <N03_001>鳥取県</N03_001><N03_004>鳥取市</N03_004>
            <N03_005></N03_005><N03_007>31201</N03_007>
          </feature>
          <feature>
            <N03_001>大阪府</N03_001><N03_004>大阪市</N03_004>
            <N03_005>北区</N03_005><N03_007>27127</N03_007>
          </feature>
        </root>""".encode("utf-8")
        rows = parse_gml(xml)
        by_name = {row["name"]: row for row in rows}
        self.assertEqual(by_name["松江市"]["code_5digit"], "32201")
        self.assertEqual(by_name["鳥取市"]["prefecture_name"], "鳥取県")
        self.assertEqual(by_name["大阪市北区"]["type"], "designated_city_ward")
        self.assertEqual(by_name["大阪市北区"]["code_5digit"], "27127")

    def test_preserves_legacy_six_digit_code_only_on_exact_name_match(self):
        xml = """<root><feature><N03_001>島根県</N03_001>
        <N03_004>松江市</N03_004><N03_007>32201</N03_007></feature></root>""".encode("utf-8")
        rows = parse_gml(xml, {("島根県", "松江市"): {"code": "322016", "kana": "まつえし"}})
        self.assertEqual(rows[0]["code"], "322016")
        self.assertEqual(rows[0]["kana"], "まつえし")
        self.assertEqual(rows[0]["code_5digit"], "32201")

    def test_rejects_records_without_official_five_digit_code(self):
        xml = """<root><feature><N03_001>島根県</N03_001>
        <N03_004>松江市</N03_004><N03_007>abc</N03_007></feature></root>""".encode("utf-8")
        self.assertEqual(parse_gml(xml), [])


if __name__ == "__main__":
    unittest.main()
