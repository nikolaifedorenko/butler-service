"""Serve the instrumented static copy on the isolated Playwright server."""

import os
from pathlib import Path

from starlette.routing import Mount

from app import main

main.STATIC_DIR = Path(os.environ["BUTLER_COVERAGE_STATIC"]).resolve(strict=True)
app = main.app

for route in app.routes:
    if isinstance(route, Mount) and route.name == "static":
        route.app = main.RevalidatingStaticFiles(directory=str(main.STATIC_DIR))
        break
else:
    raise RuntimeError("Static mount for Playwright coverage is missing")
