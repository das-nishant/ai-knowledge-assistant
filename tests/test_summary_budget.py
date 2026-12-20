import unittest

from app.rag.loader import _sample_pages


class SummaryBudgetTests(unittest.TestCase):
    def test_dense_sections_include_last_page_and_fit(self):
        sample, _ = _sample_pages(24, lambda i: "word " * 500, 24, 16000)
        self.assertLessEqual(len(sample), 16000)
        for page in range(1, 25):
            self.assertIn(f"[Page {page} of 24]", sample)
        self.assertTrue(sample.endswith("..."))

    def test_single_page_budget_and_blank_cover(self):
        sample, _ = _sample_pages(4, lambda i: "" if not i else "content", 1, 80)
        self.assertIn("[Page 2 of 4]", sample)
        self.assertEqual(_sample_pages(4, str, 2, 4), ("", 4))
