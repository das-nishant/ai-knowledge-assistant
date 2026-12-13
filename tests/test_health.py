import unittest
from unittest.mock import MagicMock, patch
from fastapi import Response
from test_api import main_app


class HealthTests(unittest.TestCase):
    def test_cold_start_does_not_trigger_inference(self):
        with patch.object(main_app, "GROQ_API_KEY", None), \
             patch.object(main_app.embeddings, "get_embedding_model") as load:
            result = main_app.health(Response(), MagicMock())
            self.assertEqual(result["rag_engine"], "unconfigured")
            load.assert_not_called()

    def test_database_outage(self):
        db = MagicMock()
        db.execute.side_effect = RuntimeError("offline")
        response = Response()
        self.assertEqual(main_app.health(response, db)["status"], "degraded")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(main_app.live()["status"], "alive")
