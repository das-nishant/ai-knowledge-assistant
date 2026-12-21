import unittest

from app.rag.loader import _sample_pages, compact_summary_sample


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

    def test_retry_preserves_nonconsecutive_labels_and_last_section(self):
        sample, _ = _sample_pages(100, lambda i: f"marker{i} " + "word " * 500, 24, 16000)
        compact = compact_summary_sample(sample, 5500)
        self.assertLessEqual(len(compact), 5500)
        labels = [line for line in sample.splitlines() if line.startswith("[Page ")]
        self.assertEqual([line for line in compact.splitlines() if line.startswith("[Page ")], labels)
        self.assertEqual(compact.count("marker"), 24)
        self.assertIn("marker99", compact)
