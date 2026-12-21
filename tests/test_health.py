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

    def test_storage_loss_and_recovery_without_restart(self):
        with patch.object(main_app, "railway_storage_status", side_effect=[
            "configured", "unmounted", "unwritable", "missing", "outside_volume", "configured"
        ]):
            for expected in [200, 503, 503, 503, 503, 200]:
                response = Response()
                result = main_app.health(response, MagicMock())
                self.assertEqual(response.status_code, expected)
                self.assertEqual(result["status"], "healthy" if expected == 200 else "degraded")
                self.assertEqual(main_app.live()["status"], "alive")
