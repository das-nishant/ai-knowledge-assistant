import unittest
from unittest.mock import patch

import httpx
from app.rag import web_loader


class WebLimitTests(unittest.TestCase):
    def test_limit_stops_reading_and_closes_stream(self):
        def parts():
            yield b"1234"
            yield b"5"
            self.fail("read beyond the limit")

        response = httpx.Response(200, content=parts())
        transport = httpx.MockTransport(lambda request: response)
        with httpx.Client(transport=transport) as client, patch.object(web_loader, "_MAX_FETCH_BYTES", 4):
            with self.assertRaisesRegex(ValueError, "too large"):
                web_loader._get_with_safe_redirects(client, "https://example.org")
            self.assertTrue(response.is_closed)

    def test_small_response_keeps_charset(self):
        def reply(request):
            self.assertEqual(request.headers["Accept-Encoding"], "identity")
            return httpx.Response(200, content=b"caf\xe9", headers={"Content-Type": "text/plain; charset=latin1"})

        with httpx.Client(transport=httpx.MockTransport(reply)) as client:
            self.assertEqual(web_loader._get_with_safe_redirects(client, "https://example.org").text, "café")
