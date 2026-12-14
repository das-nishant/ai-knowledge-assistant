"""Release every persistent client before removing its SQLite files on Windows."""
from contextlib import ExitStack, contextmanager
from tempfile import TemporaryDirectory
from unittest.mock import patch

import chromadb


@contextmanager
def temporary_chroma():
    factory = chromadb.PersistentClient
    with TemporaryDirectory() as folder, ExitStack() as clients:
        def open_client(*args, **kwargs):
            return clients.enter_context(factory(*args, **kwargs))

        with patch.object(chromadb, "PersistentClient", open_client):
            yield folder
