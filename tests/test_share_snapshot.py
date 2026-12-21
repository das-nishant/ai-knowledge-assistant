import unittest
import test_api as fixtures
from app.models import Conversation, Message


class Snapshots(unittest.TestCase):
    def test_link_freezes_public_fields_and_can_be_rotated(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, user = case._register_and_auth_headers()
        with fixtures.TestingSessionLocal() as db:
            db.add(Conversation(id=1, title="Original", user_id=user["id"], share_token="legacy"))
            db.add(Message(conversation_id=1, role="assistant", content="First",
                           sources=[{"filename": "a.pdf", "page": 1, "content": "excluded"}]))
            db.commit()
        client = case.client
        path = "/conversations/1/share"
        self.assertEqual(client.get("/shared/legacy").status_code, 410)
        self.assertIsNone(client.get("/conversations/1", headers=headers).json()["share_token"])
        def create():
            return client.post(path, headers=headers).json()["share_token"]

        token = create()
        with fixtures.TestingSessionLocal() as db:
            conv = db.get(Conversation, 1)
            self.assertNotIn("excluded", str(conv.share_snapshot))
            conv.title = "Changed"
            db.query(Message).one().content = "Regenerated"
            db.add(Message(conversation_id=1, role="user", content="Later"))
            db.commit()
        self.assertEqual(create(), token)
        result = client.get("/shared/" + token).json()
        self.assertEqual(result["title"], "Original")
        self.assertEqual([m["content"] for m in result["messages"]], ["First"])
        self.assertEqual(client.delete(path, headers=headers).status_code, 200)
        self.assertEqual(client.get("/shared/" + token).status_code, 404)
        new_token = create()
        self.assertNotEqual(token, new_token)
        self.assertEqual(len(client.get("/shared/" + new_token).json()["messages"]), 2)
