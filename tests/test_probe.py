from unittest import TestCase
import httpx
from scripts.probe import check


class ProbeTests(TestCase):
    def test_monitor_exit_codes(self):
        live = {"status": "alive"}
        ready = {"status": "healthy", "database": "connected"}
        for first, second, expected in [
            (live, ready, 0), ({}, ready, 1), (live, {}, 2),
            (live, dict(ready, railway_storage="unmounted"), 3),
            (live, dict(ready, database="disconnected"), 2), (live, None, 2),
        ]:
            def reply(request):
                return httpx.Response(200, json=first if request.url.path == "/live" else second)
            with httpx.Client(base_url="https://example.org", transport=httpx.MockTransport(reply)) as client:
                self.assertEqual(check(client), expected)
