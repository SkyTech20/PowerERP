"""
Administration module: Backups (administrators only, see powererp.modules.auth).

  GET    /api/admin/backup                 settings, last result, next run and the backup files
  PUT    /api/admin/backup                 save the settings {enabled, intervalHours, path, keep}
  POST   /api/admin/backup/run             make a backup now
  GET    /api/admin/backup/files/<name>    download a backup file (kept in the audit log: backup_downloaded)

The work is in backup.py (BackupService, container "backups": pg_dump, rotation, scheduler).
"""

from __future__ import annotations

from flask import Blueprint, Flask, jsonify, request, send_file

from powererp import database, settings
from powererp.container import Container
from powererp.core.errors import AppError, NotFound
from powererp.modules.audit import record_access

from .backup import BackupError, BackupService

__all__ = ["BackupError", "BackupService", "register"]


def _blueprint(backups: BackupService, c: Container) -> Blueprint:
    bp = Blueprint("backup", __name__)

    @bp.route("/api/admin/backup", methods=["GET"])
    def backup_settings():
        return jsonify(backups.state())

    # Its own endpoint: a logged-in administrator only (permissions.SESSION_ADMIN_ENDPOINTS, docs/decisions/0034), as
    # the download, so an Agent Key cannot point the backups to a folder it reads.
    @bp.route("/api/admin/backup", methods=["PUT"])
    def backup_settings_save():
        p = request.get_json(silent=True)
        if not isinstance(p, dict):
            raise AppError("invalid_body")
        backups.save_settings(p)
        return jsonify(backups.state())

    @bp.route("/api/admin/backup/run", methods=["POST"])
    def backup_run():
        # pg_dump can run for an hour: end the request's transaction first (what the request read or wrote so far is
        # committed), so no connection stays idle in a transaction holding locks (e.g. on settings, which would block
        # the migrations of another container) and idle_in_transaction_session_timeout cannot fail a good backup.
        # The backup reads its settings and writes its status in transactions of its own.
        database.current().commit()
        backups.run_backup("manual")
        return jsonify(backups.state())

    @bp.route("/api/admin/backup/files/<name>")
    def backup_file(name):
        path = backups.file_path(name)
        if path is None:
            raise NotFound()
        record_access(c.get("audit"), "backup_downloaded", "admin.backups", name, size=path.stat().st_size)
        return send_file(path.resolve(), as_attachment=True, download_name=name, mimetype="application/octet-stream")

    return bp


def register(app: Flask, c: Container) -> BackupService:
    backups = c.register("backups", BackupService(settings.get_setting, settings.set_setting))
    app.register_blueprint(_blueprint(backups, c))
    if not app.config.get("TESTING") and not app.config.get("ROUTES_ONLY"):  # ROUTES_ONLY: factory.routes_app
        backups.start_scheduler()
    return backups
