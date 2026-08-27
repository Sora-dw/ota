from __future__ import annotations

from ota_platform.app import app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("ota_platform.app:app", host="127.0.0.1", port=8000, reload=True)


