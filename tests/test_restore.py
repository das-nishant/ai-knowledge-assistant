from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from chromadb import PersistentClient
from scripts.verify_restore import verify


class RestoreTests(TestCase):
    def test_restored_collection_and_file_must_match(self):
        with TemporaryDirectory() as folder:
            with PersistentClient(path=folder) as client:
                collection_id = str(client.get_or_create_collection('langchain').id)
            path = Path(folder) / "test.pdf"
            path.write_bytes(b"pdf")
            row = SimpleNamespace(id=1, filepath=str(path), file_size=3,
                                  vector_collection_id=collection_id)
            self.assertEqual(verify([row], folder), 1)
            path.write_bytes(b"p")
            with self.assertRaises(RuntimeError):
                verify([row], folder)
            path.write_bytes(b"pdf")
            row.vector_collection_id = "wrong"
            with self.assertRaises(RuntimeError):
                verify([row], folder)
