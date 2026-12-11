"""python manage.py test fastapi_service"""
from datetime import datetime

from .api_testcase import ApiTestCase, api_settings, needs_fastapi


@needs_fastapi
@api_settings
class SystemApiTests(ApiTestCase):

    def test_every_answer_has_start_and_end_time(self):
        response = self.client.get("/api/health")

        start = datetime.fromisoformat(response.headers["X-Request-Start"])
        end = datetime.fromisoformat(response.headers["X-Request-End"])

        self.assertLessEqual(start, end)
        self.assertGreaterEqual(float(response.headers["X-Process-Time-Ms"]), 0)
        self.assertIn("started_at", response.json())

    def test_error_answers_are_timed_too(self):
        self.assertIn("X-Request-Start", self.client.get("/api/orders").headers)

    def test_index_lists_the_links(self):
        data = self.client.get("/api").json()

        self.assertTrue(data["base_url"].endswith("/api"))
        self.assertTrue(data["docs"].endswith("/docs"))
        found = {(row["method"], row["url"].split("/api", 1)[1]) for row in data["endpoints"]}
        self.assertIn(("GET", "/products"), found)
        self.assertIn(("POST", "/orders/checkout"), found)
