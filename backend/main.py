"""Entry point: `python -m backend.main` from the repository root."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path


def main() -> int:
    try:
        from dotenv import load_dotenv
    except ImportError:  # optional
        load_dotenv = None
    if load_dotenv is not None:
        load_dotenv(Path(__file__).resolve().parent / '.env')

    from .config import ConfigError, load_settings

    logging.basicConfig(level=os.getenv('LOG_LEVEL', 'INFO').upper(), format='%(asctime)s %(levelname)s %(name)s: %(message)s')
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2

    import uvicorn

    from .api.app import create_app

    app = create_app(settings)
    if settings.demo_mode:
        logging.getLogger('noesis').warning('Demo mode: scans read the bundled fixture repository, not GitHub')
    uvicorn.run(app, host=settings.host, port=settings.port, log_level='info', proxy_headers=False)
    return 0


if __name__ == '__main__':
    sys.exit(main())
