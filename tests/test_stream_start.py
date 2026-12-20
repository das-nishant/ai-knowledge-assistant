import json
import unittest
from unittest.mock import Mock, patch

import test_api as fixtures


class StreamStartupTests(unittest.TestCase):
    def test_setup_failure_ends_with_one_error_and_no_write(self):
        complete = Mock()
        service = fixtures.chat_service
        with patch.object(service, "get_chain", side_effect=RuntimeError("provider detail")):
            events = list(service._stream_rag_events("hello", [], [], "", [], None, complete))
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0].startswith("data: "))
        self.assertEqual(json.loads(events[0][6:])["type"], "error")
        self.assertNotIn("provider detail", events[0])
        complete.assert_not_called()
