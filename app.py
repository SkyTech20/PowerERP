"""
PowerERP: entry point. The application is built by powererp.factory.create_app(): database (DATABASE_URL,
PostgreSQL), login, the ERP modules, the PowerERP web services (PowerWARE-compatible format) used by SkyAI, backups, and the demo data of an
empty database.

Production (the Docker images): a WSGI server, `gunicorn app:app` (settings in gunicorn.conf.py).
Development:  docker compose up -d db && pip install -r requirements.txt && python app.py
Open: http://localhost:5050/

`python app.py` runs Flask's development server: never on a server. Its debugger (FLASK_DEBUG=1) runs any code
sent from the browser, so it is only turned on when ERP_ENV=development too.
"""

import os

from powererp.container import container_of
from powererp.factory import create_app

app = create_app()


def debug_enabled() -> bool:
    """FLASK_DEBUG=1 is honoured only with ERP_ENV=development."""
    return os.environ.get("FLASK_DEBUG") == "1" and os.environ.get("ERP_ENV", "").strip().lower() == "development"


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5050"))
    c = container_of(app)
    if os.environ.get("FLASK_DEBUG") == "1" and not debug_enabled():
        print("PowerERP: FLASK_DEBUG=1 ignored (set ERP_ENV=development to turn the debugger on)")
    print(f"PowerERP: http://localhost:{port}/ (data: {c.get('demo').name}, database: {c.get('database_url')})")
    print("PowerERP: development server; on a server run `gunicorn app:app` (see gunicorn.conf.py)")
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=port, debug=debug_enabled())
