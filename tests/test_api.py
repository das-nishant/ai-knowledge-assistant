import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

# Configure isolated test environment before importing app modules
_TMP_DIR = tempfile.TemporaryDirectory()
os.environ["ENVIRONMENT"] = "test"
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["SECRET_KEY"] = "test-secret-key-for-unit-tests-only"
os.environ["GROQ_API_KEY"] = "gsk_test_dummy_key"
os.environ["UPLOAD_DIR"] = os.path.join(_TMP_DIR.name, "documents")
os.environ["CHROMA_PERSIST_DIR"] = os.path.join(_TMP_DIR.name, "chroma_db")

from fastapi.testclient import TestClient
from langchain_core.documents import Document as LCDocument
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.api.document as document_api
import app.core.database as core_database
import app.main as main_app
from app.core.database import Base, get_db
from app.rag import retriever
from app.rag.splitter import clean_text
from app.services import chat_service


TEST_ENGINE = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=TEST_ENGINE)

# Point module-level engine/SessionLocal at isolated SQLite DB for background tasks & lifespan
core_database.engine = TEST_ENGINE
core_database.SessionLocal = TestingSessionLocal
main_app.engine = TEST_ENGINE
document_api.SessionLocal = TestingSessionLocal


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


main_app.app.dependency_overrides[get_db] = override_get_db


def seed_indexed_document(user_id):
    with TestingSessionLocal() as db:
        doc = document_api.Document(filename="fixture.txt", filepath="fixture.txt",
                                    user_id=user_id, status="indexed")
        db.add(doc)
        db.commit()
        return [LCDocument(page_content="Fixture evidence", metadata={
            "document_id": doc.id, "user_id": user_id, "index_key": doc.index_key,
        })]


class ApiIntegrationTests(unittest.TestCase):
    def test_clear_history_batches_message_reads_and_preserves_other_users(self):
        from sqlalchemy import event
        from app.models.conversation import Conversation
        from app.models.message import Message
        from app.repositories.conversation_repository import delete_all_conversations_by_user

        _, owner = self._register_and_auth_headers()
        _, other = self._register_and_auth_headers(email="other@example.com")
        with TestingSessionLocal.begin() as db:
            for user in [owner] * 100 + [other]:
                db.add(Conversation(user_id=user["id"], messages=[
                    Message(role="user", content="question"), Message(role="assistant", content="answer"),
                ]))

        reads = []
        def record(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                reads.append(statement)

        with TestingSessionLocal() as db:
            event.listen(TEST_ENGINE, "before_cursor_execute", record)
            try:
                self.assertEqual(delete_all_conversations_by_user(db, owner["id"]), 100)
            finally:
                event.remove(TEST_ENGINE, "before_cursor_execute", record)
            self.assertLessEqual(len(reads), 2)
            self.assertEqual(db.query(Conversation).one().user_id, other["id"])
            self.assertEqual(db.query(Message).count(), 2)
            self.assertEqual(delete_all_conversations_by_user(db, owner["id"]), 0)

    def test_delayed_turn_cannot_attach_to_replacement_chat(self):
        from app.repositories.conversation_repository import delete_conversation
        from fastapi import HTTPException

        _, user = self._register_and_auth_headers()
        uid = user["id"]
        with TestingSessionLocal() as db, patch.object(chat_service, "generate_title", return_value="Test"), \
             patch.object(chat_service, "_run_rag_pipeline", return_value=("answer", [])) as pipeline:
            old = chat_service.generate_response(db, "original", uid)["conversation_id"]

            def replace(*args, **kwargs):
                with TestingSessionLocal() as other:
                    delete_conversation(other, old, uid)
                    pipeline.side_effect = None
                    chat_service.generate_response(other, "replacement", uid)
                return "late answer", []

            pipeline.side_effect = replace
            with self.assertRaises(HTTPException) as caught:
                chat_service.generate_response(db, "old followup", uid, conversation_id=old)
            self.assertEqual(caught.exception.status_code, 404)
            messages = db.query(chat_service.Message).order_by(chat_service.Message.id).all()
            self.assertEqual([m.content for m in messages], ["replacement", "answer"])

    @classmethod
    def setUpClass(cls):
        Base.metadata.create_all(bind=TEST_ENGINE)
        cls.client = TestClient(main_app.app)

    def setUp(self):
        Base.metadata.drop_all(bind=TEST_ENGINE)
        Base.metadata.create_all(bind=TEST_ENGINE)

    def _register_and_auth_headers(self, email="alice@example.com", name="Alice Dev", password="orchard sparrow blue trail"):
        res = self.client.post(
            "/auth/register",
            json={"name": name, "email": email, "password": password},
        )
        self.assertEqual(res.status_code, 200, res.text)
        token = res.json()["access_token"]
        return {"Authorization": f"Bearer {token}"}, res.json()["user"]

    def test_browser_session_requires_cookie_and_matching_header(self):
        client = TestClient(main_app.app)
        credentials = {"email": "browser@example.com", "password": "long test river stone"}
        created = client.post("/auth/register", headers={"X-Session-ID": "new"},
                              json={"name": "Browser", **credentials})
        self.assertEqual(created.status_code, 200)
        self.assertNotIn("access_token", created.json())
        self.assertIn("HttpOnly", created.headers["set-cookie"])
        self.assertEqual(created.headers["cache-control"], "no-store")
        headers = {"X-Session-ID": created.json()["session_id"]}
        self.assertEqual(client.get("/auth/me").status_code, 401)
        self.assertEqual(client.get("/auth/me", headers={"X-Session-ID": "other"}).status_code, 401)
        self.assertEqual(client.post("/auth/logout").status_code, 401)
        self.assertEqual(client.get("/auth/me", headers=headers).status_code, 200)
        changed = client.put("/auth/change-password", headers=headers, json={
            "current_password": credentials["password"], "new_password": "new long test forest trail",
        })
        self.assertEqual(changed.status_code, 200)
        self.assertNotIn("access_token", changed.json())
        self.assertEqual(client.get("/auth/me", headers=headers).status_code, 401)
        rotated = {"X-Session-ID": changed.json()["session_id"]}
        self.assertEqual(client.post("/auth/logout", headers=rotated).status_code, 204)
        self.assertFalse(client.cookies)
        self.assertEqual(client.get("/auth/me", headers=rotated).status_code, 401)

    def test_production_browser_login_cookie(self):
        password = "example orchard blue trail"
        self._register_and_auth_headers(password=password)
        with patch("app.core.browser_session.SECURE", True), \
             patch("app.core.browser_session.COOKIE", "__Host-assistant"):
            result = TestClient(main_app.app, base_url="https://testserver").post(
                "/auth/login", headers={"X-Session-ID": "new"},
                json={"email": "alice@example.com", "password": password})
        self.assertNotIn("access_token", result.json())
        cookie = result.headers["set-cookie"]
        for part in ("__Host-assistant=", "HttpOnly", "Secure", "Path=/", "SameSite=none"):
            self.assertIn(part, cookie)
        self.assertNotIn("Domain=", cookie)

    def test_swagger_bearer_with_json_login(self):
        schema = self.client.get("/openapi.json").json()
        scheme = schema["components"]["securitySchemes"]["HTTPBearer"]
        self.assertEqual((scheme["type"], scheme["scheme"], scheme["bearerFormat"]),
                         ("http", "bearer", "JWT"))
        paths = schema["paths"]
        self.assertFalse(paths["/auth/login"]["post"].get("security"))
        for path, method in (("/auth/me", "get"), ("/auth/profile", "put"), ("/chat", "post")):
            self.assertEqual(paths[path][method]["security"], [{"HTTPBearer": []}])

        _, user = self._register_and_auth_headers()
        login = self.client.post("/auth/login", json={"email": user["email"], "password": "orchard sparrow blue trail"})
        self.assertEqual(login.status_code, 200)
        token = login.json()["access_token"]
        profile = self.client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.json()["id"], user["id"])
        for headers in ({}, {"Authorization": "Basic abc"}, {"Authorization": "Bearer invalid"}):
            denied = self.client.get("/auth/me", headers=headers)
            self.assertEqual(denied.status_code, 401)
            self.assertEqual(denied.headers["WWW-Authenticate"], "Bearer")

    def test_chat_rejects_stale_ids_and_rolls_back_failures(self):
        from sqlalchemy.exc import SQLAlchemyError
        from app.models import Conversation, Message
        headers, user = self._register_and_auth_headers()
        hits = seed_indexed_document(user["id"])
        other, _ = self._register_and_auth_headers(email="other@example.com")
        with patch.object(chat_service, "retrieve_documents", return_value=hits), patch.object(chat_service, "get_chain") as chain, patch.object(
            chat_service, "generate_title", return_value="Title"
        ):
            chain.return_value.invoke.side_effect = RuntimeError("offline")
            self.assertEqual(self.client.post("/chat", json={"message": "Q"}, headers=headers).status_code, 503)
            chain.return_value.invoke.side_effect = None
            chain.return_value.invoke.return_value = "Answer"
            with patch.object(chat_service, "touch_conversation", side_effect=SQLAlchemyError("internal")):
                res = self.client.post("/chat", json={"message": "Q"}, headers=headers)
                self.assertEqual(res.status_code, 503)
                self.assertNotIn("internal", res.text)
            with TestingSessionLocal() as db:
                self.assertEqual(db.query(Conversation).count(), 0)
                self.assertEqual(db.query(Message).count(), 0)
            result = self.client.post("/chat", json={"message": "Q"}, headers=headers).json()
            for cid in (result["conversation_id"], 999):
                res = self.client.post("/chat", json={"message": "Q", "conversation_id": cid}, headers=other)
                self.assertEqual(res.status_code, 404)
            self.assertEqual(self.client.get("/conversations", headers=other).json(), [])
            self.assertEqual(chain.return_value.invoke.call_count, 3)

    def test_pagination_filters_before_count_and_preserves_message_order(self):
        from app.models import Conversation, Message, Document
        headers, user = self._register_and_auth_headers()
        other, _ = self._register_and_auth_headers(email="other@example.com")
        with TestingSessionLocal.begin() as db:
            for i in range(3):
                db.add(Conversation(id=i+1, user_id=user["id"], title=f"Topic {i}"))
                db.add(Document(id=i+1, user_id=user["id"], filename=f"file{i}.pdf", filepath="test"))
            db.flush()
            for i in range(6):
                db.add(Message(conversation_id=1, role="user", content=str(i)))
        for path in ("/documents", "/conversations"):
            response = self.client.get(path + "?limit=1&offset=1", headers=headers)
            self.assertEqual(response.headers["x-total-count"], "3")
            self.assertEqual([item["id"] for item in response.json()], [2])
            self.assertEqual(self.client.get(path + "?limit=101", headers=headers).status_code, 422)
            self.assertEqual(self.client.get(path + "?offset=-1", headers=headers).status_code, 422)
            self.assertEqual(self.client.get(path + "?search=1", headers=headers).headers["x-total-count"], "1")
            self.assertEqual(self.client.get(path, headers=other).headers["x-total-count"], "0")
        detail = self.client.get("/conversations/1?limit=2&offset=2", headers=headers)
        self.assertEqual(detail.headers["x-total-count"], "6")
        self.assertEqual([m["content"] for m in detail.json()["messages"]], ["2", "3"])
        self.assertEqual(self.client.get("/documents/stats", headers=headers).json()["total_documents"], 3)

    def test_regeneration_preserves_original_on_provider_failure(self):
        headers, user = self._register_and_auth_headers()
        hits = seed_indexed_document(user["id"])
        chain = MagicMock()
        chain.invoke.side_effect = ["Original", RuntimeError("413"), RuntimeError("offline")]
        with patch.object(chat_service, "retrieve_documents", return_value=hits), patch.object(chat_service, "generate_title", return_value="Test"), patch.object(
            chat_service, "get_chain", return_value=chain
        ):
            result = self.client.post("/chat", json={"message": "Question"}, headers=headers)
            url = f"/conversations/{result.json()['conversation_id']}"
            before = self.client.get(url, headers=headers).json()
            self.assertEqual(self.client.post(url + "/regenerate", headers=headers).status_code, 503)
            self.assertEqual(self.client.get(url, headers=headers).json(), before)

    def test_regeneration_keeps_answer_if_retrieval_loses_sources(self):
        headers, _ = self._register_and_auth_headers()
        source = {"filename": "a.pdf", "page": 1, "content": "Original evidence"}
        with patch.object(chat_service, "retrieve_documents", return_value=[]), patch.object(chat_service, "generate_title", return_value="Test"), patch.object(
            chat_service, "_run_rag_pipeline", side_effect=[("Answer", [source]), ("No context", [])]
        ):
            result = self.client.post("/chat", json={"message": "Question"}, headers=headers)
            url = f"/conversations/{result.json()['conversation_id']}"
            before = self.client.get(url, headers=headers).json()
            self.assertEqual(self.client.post(url + "/regenerate", headers=headers).status_code, 503)
            self.assertEqual(self.client.get(url, headers=headers).json(), before)

    def test_health_and_home(self):
        res = self.client.get("/health")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["status"], "healthy")
        self.assertEqual(body["database"], "connected")

    def test_registration_duplicate_after_precheck(self):
        from app.models.user import User

        self._register_and_auth_headers()
        payload = {"name": "Other", "email": "ALICE@example.com", "password": "second test green river"}
        # Both requests saw a free address before the first transaction committed.
        with patch("app.api.auth.get_user_by_email", return_value=None):
            response = self.client.post("/auth/register", json=payload)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"detail": "Email address already registered"})
        with TestingSessionLocal() as db:
            self.assertEqual(db.query(User).one().name, "Alice Dev")

    def test_registration_postgres_email_conflict(self):
        from types import SimpleNamespace
        from sqlalchemy.exc import IntegrityError

        duplicate = Exception("duplicate")
        duplicate.pgcode = "23505"
        duplicate.diag = SimpleNamespace(table_name="users", constraint_name="ix_users_email")
        with patch.object(TestingSessionLocal.class_, "commit", side_effect=IntegrityError("INSERT", {}, duplicate)):
            response = self.client.post("/auth/register", json={
                "name": "Alice", "email": "alice@example.com", "password": "orchard sparrow blue trail",
            })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"detail": "Email address already registered"})

    def test_registration_unrelated_constraint_is_server_error(self):
        from sqlalchemy.exc import IntegrityError

        error = IntegrityError("INSERT", {}, Exception("UNIQUE constraint failed: users.id"))
        with patch.object(TestingSessionLocal.class_, "commit", side_effect=error):
            response = self.client.post("/auth/register", json={
                "name": "Alice", "email": "alice@example.com", "password": "orchard sparrow blue trail",
            })
        self.assertEqual(response.status_code, 503)

    def test_auth_validation_profile_and_password(self):
        # Whitespace-only name must fail validation
        bad_reg = self.client.post(
            "/auth/register",
            json={"name": "   ", "email": "ws@example.com", "password": "orchard sparrow blue trail"},
        )
        self.assertEqual(bad_reg.status_code, 422)

        headers, user = self._register_and_auth_headers()
        self.assertEqual(user["name"], "Alice Dev")

        # Update profile rejects whitespace-only names
        bad_prof = self.client.put("/auth/profile", json={"name": "  "}, headers=headers)
        self.assertEqual(bad_prof.status_code, 422)

        ok_prof = self.client.put("/auth/profile", json={"name": "  Alice Updated  "}, headers=headers)
        self.assertEqual(ok_prof.status_code, 200)
        self.assertEqual(ok_prof.json()["name"], "Alice Updated")

        # Wrong current password rejected
        bad_pw = self.client.put(
            "/auth/change-password",
            json={"current_password": "wrong", "new_password": "indigo sail walnut bridge"},
            headers=headers,
        )
        self.assertEqual(bad_pw.status_code, 400)

        ok_pw = self.client.put(
            "/auth/change-password",
            json={"current_password": "orchard sparrow blue trail", "new_password": "indigo sail walnut bridge"},
            headers=headers,
        )
        self.assertEqual(ok_pw.status_code, 200)
        self.assertEqual(self.client.get("/auth/me", headers=headers).status_code, 401)
        refreshed = {"Authorization": "Bearer " + ok_pw.json()["access_token"]}
        self.assertEqual(self.client.get("/auth/me", headers=refreshed).status_code, 200)

        # Login works with new password
        login_res = self.client.post(
            "/auth/login",
            json={"email": "alice@example.com", "password": "indigo sail walnut bridge"},
        )
        self.assertEqual(login_res.status_code, 200)

    def test_document_upload_collision_validation_and_background_status(self):
        headers, _ = self._register_and_auth_headers()

        # Unsupported extension rejected
        res_unsupported = self.client.post(
            "/documents/upload",
            files={"file": ("script.exe", b"hello", "application/octet-stream")},
            headers=headers,
        )
        self.assertEqual(res_unsupported.status_code, 400)

        # Empty PDF rejected
        res_empty = self.client.post(
            "/documents/upload",
            files={"file": ("empty.pdf", b"", "application/pdf")},
            headers=headers,
        )
        self.assertEqual(res_empty.status_code, 400)

        # Oversized upload rejected (temporarily lower limit)
        with patch.object(document_api, "MAX_UPLOAD_SIZE_BYTES", 5):
            res_big = self.client.post(
                "/documents/upload",
                files={"file": ("big.pdf", b"%PDF-1.4-too-big", "application/pdf")},
                headers=headers,
            )
        self.assertEqual(res_big.status_code, 413)

        # Two uploads with the SAME filename do not overwrite on disk or expose filepath
        fake_pages = [LCDocument(page_content="Artificial intelligence fundamentals.", metadata={"page": 0})]
        with patch("app.api.document.load_pdf", return_value=fake_pages), \
             patch("app.api.document.upload_collection_id", return_value="test"), \
             patch("app.api.document.prepare_index") as mock_vs:
            res1 = self.client.post(
                "/documents/upload",
                files={"file": ("same.pdf", b"%PDF-1.4 first", "application/pdf")},
                headers=headers,
            )
            res2 = self.client.post(
                "/documents/upload",
                files={"file": ("same.pdf", b"%PDF-1.4 second", "application/pdf")},
                headers=headers,
            )

        self.assertEqual(res1.status_code, 200)
        self.assertEqual(res2.status_code, 200)
        self.assertNotIn("filepath", res1.json())
        self.assertNotEqual(res1.json()["id"], res2.json()["id"])
        self.assertEqual(mock_vs.call_count, 2)

        # Background indexing updates status and page_count
        docs_res = self.client.get("/documents", headers=headers)
        self.assertEqual(docs_res.status_code, 200)
        docs = docs_res.json()
        self.assertEqual(len(docs), 2)
        for d in docs:
            self.assertEqual(d["status"], "indexed")
            self.assertEqual(d["page_count"], 1)

        # Failed PDF extraction sets status='failed' instead of fake 'indexed'
        with patch("app.api.document.upload_collection_id", return_value="test"), \
             patch("app.api.document.load_pdf", side_effect=RuntimeError("Encrypted PDF")):
            res_bad = self.client.post(
                "/documents/upload",
                files={"file": ("locked.pdf", b"%PDF-1.4 locked", "application/pdf")},
                headers=headers,
            )
        self.assertEqual(res_bad.status_code, 200)
        docs_after = self.client.get("/documents", headers=headers).json()
        locked = next(d for d in docs_after if d["filename"] == "locked.pdf")
        self.assertEqual(locked["status"], "failed")

    def test_chat_regenerate_and_bulk_delete(self):
        headers, user = self._register_and_auth_headers()

        with TestingSessionLocal() as db:
            db.add(document_api.Document(id=1, user_id=user["id"], filename="notes.pdf", filepath="notes.pdf"))
            db.commit()
        fake_llm = MagicMock()
        fake_llm.invoke.return_value = MagicMock(content="AI Knowledge Title")
        fake_chain = MagicMock()
        fake_chain.invoke.side_effect = ["First answer [Page 1]", "Regenerated answer [Page 1]"]
        retrieved_docs = [
            LCDocument(
                page_content="Page 1 of notes.pdf: Neural networks learn patterns.",
                metadata={"filename": "notes.pdf", "page": 1, "document_id": 1, "user_id": user["id"]},
            )
        ]

        with patch("app.services.chat_service.get_llm", return_value=fake_llm), \
             patch("app.services.chat_service.get_chain", return_value=fake_chain), \
             patch("app.services.chat_service.retrieve_documents", return_value=retrieved_docs):

            chat_res = self.client.post(
                "/chat",
                json={"message": "What are neural networks?"},
                headers=headers,
            )
            self.assertEqual(chat_res.status_code, 200)
            self.assertEqual(len(chat_res.json()["sources"]), 1)
            conv_id = chat_res.json()["conversation_id"]
            self.assertEqual(chat_res.json()["response"], "First answer [Page 1]")

            # Regenerate must replace the assistant reply WITHOUT duplicating the user message
            regen_res = self.client.post(
                f"/conversations/{conv_id}/regenerate",
                json={},
                headers=headers,
            )
            self.assertEqual(regen_res.status_code, 200)
            self.assertEqual(regen_res.json()["response"], "Regenerated answer [Page 1]")

        detail = self.client.get(f"/conversations/{conv_id}", headers=headers).json()
        self.assertEqual(len(detail["messages"]), 2)
        self.assertEqual([m["role"] for m in detail["messages"]], ["user", "assistant"])
        self.assertEqual(detail["messages"][1]["content"], "Regenerated answer [Page 1]")

        # Conversation summary list reflects exact count without N+1 errors
        convs = self.client.get("/conversations", headers=headers).json()
        self.assertEqual(len(convs), 1)
        self.assertEqual(convs[0]["message_count"], 2)

        # Rename validates non-empty title and formats preview
        rename_res = self.client.patch(
            f"/conversations/{conv_id}",
            json={"title": "  Renamed Chat  "},
            headers=headers,
        )
        self.assertEqual(rename_res.status_code, 200)
        self.assertEqual(rename_res.json()["title"], "Renamed Chat")

        # Another user cannot read, rename, regenerate, or delete Alice's conversation
        bob_headers, _ = self._register_and_auth_headers(email="bob@example.com", name="Bob Dev")
        self.assertEqual(self.client.get(f"/conversations/{conv_id}", headers=bob_headers).status_code, 404)
        self.assertEqual(
            self.client.patch(f"/conversations/{conv_id}", json={"title": "Hijacked"}, headers=bob_headers).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(f"/conversations/{conv_id}/regenerate", json={}, headers=bob_headers).status_code,
            404,
        )
        self.assertEqual(self.client.delete(f"/conversations/{conv_id}", headers=bob_headers).status_code, 404)

        # Bulk delete clears all conversations
        del_all = self.client.delete("/conversations", headers=headers)
        self.assertEqual(del_all.status_code, 200)
        self.assertEqual(del_all.json()["deleted_count"], 1)
        self.assertEqual(self.client.get("/conversations", headers=headers).json(), [])

    def test_document_tenant_isolation(self):
        alice_headers, _ = self._register_and_auth_headers(email="a@example.com", name="Alice")
        bob_headers, _ = self._register_and_auth_headers(email="b@example.com", name="Bob")

        fake_pages = [LCDocument(page_content="Private data.", metadata={"page": 0})]
        with patch("app.api.document.load_pdf", return_value=fake_pages), \
             patch("app.api.document.upload_collection_id", return_value="test"), \
             patch("app.api.document.prepare_index"):
            up_res = self.client.post(
                "/documents/upload",
                files={"file": ("secret.pdf", b"%PDF-1.4 secret", "application/pdf")},
                headers=alice_headers,
            )
        doc_id = up_res.json()["id"]

        self.assertEqual(self.client.get("/documents", headers=bob_headers).json(), [])
        self.assertEqual(self.client.post(f"/documents/{doc_id}/summary", headers=bob_headers).status_code, 404)
        self.assertEqual(self.client.delete(f"/documents/{doc_id}", headers=bob_headers).status_code, 404)

    def test_document_summary_uses_sampled_text_and_rate_limit_fallback(self):
        headers, _ = self._register_and_auth_headers(email="sum@example.com", name="Sum User")
        fake_pages = [LCDocument(page_content="Intro content", metadata={"page": 0})]
        with patch("app.api.document.load_pdf", return_value=fake_pages), \
             patch("app.api.document.upload_collection_id", return_value="test"), \
             patch("app.api.document.prepare_index"):
            up_res = self.client.post(
                "/documents/upload",
                files={"file": ("report.pdf", b"%PDF-1.4 report", "application/pdf")},
                headers=headers,
            )
        doc_id = up_res.json()["id"]

        fake_llm = MagicMock()
        fake_llm.invoke.side_effect = [
            RuntimeError("413 rate_limit_exceeded TPM"),
            MagicMock(content="## 📌 Executive Summary\nCompact summary ok. [Page 1]"),
        ]

        with patch("app.api.document.extract_summary_sample", return_value=("[Page 1 of 50]\nPage 1...\n\n[Page 50 of 50]\nPage 50...", 50)), \
             patch("app.api.document.ChatGroq", return_value=fake_llm):
            sum_res = self.client.post(f"/documents/{doc_id}/summary", headers=headers)

        self.assertEqual(sum_res.status_code, 200, sum_res.text)
        self.assertIn("Compact summary ok.", sum_res.json()["summary"])
        self.assertEqual(fake_llm.invoke.call_count, 2)
        for attempt in fake_llm.invoke.call_args_list:
            rules, source = attempt.args[0]
            self.assertEqual(rules[0], "system")
            self.assertIn("Omit unsupported interpretations", rules[1])
            self.assertNotIn("Core Takeaways", rules[1])
            self.assertNotIn("Suggested Follow-Up Questions", rules[1])
            self.assertIn("[Page X]", rules[1])
            self.assertNotIn("Page 50...", rules[1])
            self.assertEqual(source[0], "human")
            self.assertIn("Page 50...", source[1])
        self.assertEqual(self.client.get("/auth/usage", headers=headers).json()["queries_today"], 1)
        with patch("app.services.usage_service.USER_DAILY_QUERY_LIMIT", 1), \
             patch("app.api.document.extract_summary_sample") as extract:
            self.assertEqual(self.client.post(f"/documents/{doc_id}/summary", headers=headers).status_code, 429)
            self.assertEqual(self.client.post("/chat", json={"message": "Hello"}, headers=headers).status_code, 429)
            extract.assert_not_called()


class RagHelperTests(unittest.TestCase):
    def test_storage_check_requires_both_paths(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, RAILWAY_VOLUME_MOUNT_PATH=root), patch.object(
            os.path, "ismount", return_value=True
        ), patch.object(main_app, "UPLOAD_DIR", root):
            with patch.object(main_app, "CHROMA_PERSIST_DIR", str(Path(root).parent)):
                self.assertEqual(main_app.railway_storage_status(), "outside_volume")
            with patch.object(main_app, "CHROMA_PERSIST_DIR", root):
                self.assertEqual(main_app.railway_storage_status(), "configured")

    def test_extract_summary_sample_distributes_across_large_pdf(self):
        from app.rag.loader import extract_summary_sample

        fake_pages = [MagicMock() for _ in range(100)]
        for idx, p in enumerate(fake_pages):
            p.extract_text.return_value = f"Section content for page {idx + 1}"

        fake_reader = MagicMock()
        fake_reader.pages = fake_pages

        with patch("app.rag.loader.PdfReader", return_value=fake_reader):
            sample, total = extract_summary_sample("dummy.pdf", max_pages=5, max_chars=5000)

        self.assertEqual(total, 100)
        self.assertIn("[Page 1 of 100]", sample)
        self.assertIn("[Page 100 of 100]", sample)
        self.assertEqual(sum(1 for p in fake_pages if p.extract_text.called), 5)
    def test_clean_text_fixes_hyphenation_and_whitespace(self):
        raw = "Neural net-\nworks   use\t\tlayers.\n\n\n\nNext section."
        self.assertEqual(clean_text(raw), "Neural networks use layers.\n\nNext section.")

    def test_extract_target_page(self):
        self.assertEqual(chat_service.extract_target_page("Summarize page 12"), 12)
        self.assertEqual(chat_service.extract_target_page("Check p. 5"), 5)
        self.assertIsNone(chat_service.extract_target_page("No page mentioned"))
        self.assertEqual(chat_service.extract_target_pages("Explain pages 10-12"), [10, 11, 12])

    def test_hybrid_rrf_and_priority_keywords(self):
        keywords = retriever.extract_priority_keywords("How does ResNet-50 handle vanishing gradients?")
        self.assertIn("ResNet-50", keywords)

        d1 = LCDocument(page_content="General neural networks overview", metadata={"filename": "a.pdf", "page": 1})
        d2 = LCDocument(page_content="ResNet-50 uses residual skip connections", metadata={"filename": "a.pdf", "page": 4})
        fused = retriever.rerank_with_rrf([[d1, d2], [d2]], query="ResNet-50 skip connections", top_k=2)
        self.assertEqual(fused[0].metadata["page"], 4)

    def test_plan_search_queries_expands_comparison(self):
        fake_llm = MagicMock()
        fake_llm.invoke.return_value = MagicMock(content="ResNet-50 architecture\nVGG-16 architecture")

        with patch("app.services.chat_service.get_llm", return_value=fake_llm):
            queries = chat_service.plan_search_queries("Compare ResNet-50 vs VGG-16 architectures", [])

        self.assertGreaterEqual(len(queries), 2)
        self.assertIn("ResNet-50 architecture", queries)

    def test_reformulate_query_handles_followup_phrases(self):
        from langchain_core.messages import HumanMessage, AIMessage
        history = [HumanMessage(content="Explain perceptrons"), AIMessage(content="A perceptron is a linear classifier.")]
        fake_llm = MagicMock()
        fake_llm.invoke.return_value = MagicMock(content="What about perceptron training weights in detail?")

        with patch("app.services.chat_service.get_llm", return_value=fake_llm):
            out = chat_service.reformulate_query(
                "What about the weight update formula used during training sessions?",
                history,
            )
        self.assertIn("perceptron", out.lower())
        fake_llm.invoke.assert_called_once()

    def test_retrieve_documents_mmr_runtime_fallback(self):
        mmr_retriever = MagicMock()
        mmr_retriever.invoke.side_effect = RuntimeError("MMR failed on small collection")
        sim_retriever = MagicMock()
        sim_retriever.invoke.return_value = [LCDocument(page_content="query result", metadata={"page": 1})]

        with patch.object(retriever, "_keyword_exact_search", return_value=[]), \
             patch("app.rag.retriever.get_retriever", side_effect=[mmr_retriever, sim_retriever]) as mock_get:
            docs = retriever.retrieve_documents("query", user_id=1, top_k=6, search_type="mmr")

        self.assertEqual(len(docs), 1)
        self.assertEqual(mock_get.call_count, 2)
        self.assertEqual(mock_get.call_args_list[1].kwargs["search_type"], "similarity")


if __name__ == "__main__":
    unittest.main()
