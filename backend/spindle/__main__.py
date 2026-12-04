from __future__ import annotations

import os

import uvicorn

from .app import create_app
from .config import Settings


def main() -> None:
    settings = Settings()
    settings.ensure_dirs()
    port = int(os.environ.get("SPINDLE_PORT", "8000"))
    url = f"http://127.0.0.1:{port}/#token={settings.token}"

    print()
    print("Spindle local server", flush=True)
    print(f"  workspace: {settings.workspace}", flush=True)
    print(f"  open:      {url}", flush=True)
    print("  The token is local-only; restarting generates a new one.", flush=True)
    print()

    app = create_app(settings)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")


if __name__ == "__main__":
    main()
