"""Run the isolated browser API until the Playwright parent closes stdin."""
import os
from threading import Thread

import uvicorn


if __name__ == "__main__":
    if os.environ.get("ENVIRONMENT") != "test":
        raise RuntimeError("Browser API requires an isolated test environment")
    from app.main import app

    server = uvicorn.Server(uvicorn.Config(app, port=8198, log_level="warning"))

    def stop_on_eof():
        os.read(0, 1)
        server.should_exit = True

    Thread(target=stop_on_eof, daemon=True).start()
    server.run()
