from unittest import TestCase
from unittest.mock import Mock
from scripts.check_rag import evaluate


class EvaluationTests(TestCase):
    def test_answer_scope_and_refusal(self):
        first, second = [
            (code, [{"document_id": i, "page": 1, "filename": "example.pdf"}])
            for i, code in enumerate(["LIME-734", "PEAR-905"], start=1)
        ]
        refusal = ("Based on the uploaded documents, this specific information is not mentioned.", [])
        evaluate(Mock(side_effect=[first, second, refusal]))
        for bad in [
            [("LIME-734 PEAR-905", first[1]), second, refusal],
            [(first[0], second[1]), second, refusal],
            [first, second, ("42", [])],
        ]:
            with self.assertRaises(ValueError):
                evaluate(Mock(side_effect=bad))
