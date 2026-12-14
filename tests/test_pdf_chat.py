"""Real PDF extraction, Chroma indexing, search and chat persistence, offline."""
import io
import unittest
from unittest.mock import patch

from chroma_fixture import temporary_chroma

from langchain_core.embeddings import DeterministicFakeEmbedding
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

import test_api as fixtures
from app.rag import vectorstore


def sample_pdf(code):
    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    page = writer.add_blank_page(2000, 200)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
    })
    stream = DecodedStreamObject()
    text = "Orchard report " * 15 + code
    stream.set_data(f"BT /F1 10 Tf 10 100 Td ({text}) Tj ET".encode())
    page[NameObject("/Contents")] = stream
    data = io.BytesIO()
    writer.write(data)
    return data.getvalue()


class PdfChatTests(unittest.TestCase):
    def test_matching_filenames_and_prefixes_keep_both_sources(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, _ = case._register_and_auth_headers()
        service = fixtures.chat_service
        with temporary_chroma() as folder, \
             patch.object(vectorstore, "CHROMA_PERSIST_DIR", folder), \
             patch.object(vectorstore, "get_embedding_model", return_value=DeterministicFakeEmbedding(size=32)), \
             patch.object(service, "generate_title", return_value="Orchard"), \
             patch.object(service, "get_chain") as chain:
            for code in ["ALPHA", "BETA"]:
                upload = case.client.post("/documents/upload", headers=headers,
                    files={"file": ("notes.pdf", sample_pdf(code), "application/pdf")})
                self.assertEqual(upload.status_code, 200)
            docs = case.client.get("/documents", headers=headers).json()
            self.assertEqual([d["status"] for d in docs], ["indexed", "indexed"])
            chain.return_value.invoke.return_value = "ALPHA and BETA [Page 2]"
            response = case.client.post("/chat", headers=headers,
                json={"message": "List Orchard codes on page 2"})
            self.assertEqual(response.status_code, 200)
            context = chain.return_value.invoke.call_args.args[0]["context"]
            for code in ["ALPHA", "BETA"]:
                self.assertEqual(context.count(code), 1)
            reply = response.json()
            self.assertEqual([s["page"] for s in reply["sources"]], [2, 2])
            self.assertEqual({s["document_id"] for s in reply["sources"]}, {d["id"] for d in docs})
            saved = case.client.get(f"/conversations/{reply['conversation_id']}", headers=headers)
            self.assertEqual(saved.json()["messages"][-1]["sources"], reply["sources"])
