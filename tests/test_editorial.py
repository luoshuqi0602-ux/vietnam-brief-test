import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import editorial

class EditorialTests(unittest.TestCase):
    def test_front_includes_each_country_once(self):
        items = [dict(uid=str(i), country_code=c, country_zh=c, title="A < B", summary="brief",
                      published_display="12:00",source_name="Daily",photo="") for i,c in enumerate(["vn","vn","id","tl"])]
        rendered = editorial.front_page(items)
        self.assertEqual(rendered.count("data-uid="),3)
        self.assertIn("A &lt; B",rendered)
        self.assertEqual(editorial.front_page([]),"")

    def test_local_image(self):
        self.assertEqual(editorial.photo_href({"local_image":"images/a.png"},"countries/th"),"../countries/th/images/a.png")
        self.assertEqual(editorial.photo_href({"local_image":"https://example.com/images/a.png"},""),"")

    def test_source_warning(self):
        self.assertEqual(editorial.source_note([{"name":"Online"}]),"")
        self.assertIn("Actual",editorial.source_note([{"name":"Original","used_fallback":True,"actual_source":"Actual"}]))
