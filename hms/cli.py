"""Operational commands: `flask --app run <command>`."""
import getpass
import json
from datetime import date

import click
from flask import current_app

from . import backup as bk
from . import db


def register(app):
    @app.cli.command("migrate")
    def migrate_cmd():
        """Apply pending database migrations."""
        applied = db.migrate()
        click.echo(f"Schema version {db.schema_version()} (applied: {applied or 'none'})")

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.option("--full-name", default="Administrator")
    def create_admin(username, full_name):
        """Create an administrator (asks for a password that meets the policy)."""
        from .auth import create_user
        pw = getpass.getpass("Password: ")
        if pw != getpass.getpass("Repeat password: "):
            raise click.ClickException("Passwords do not match")
        try:
            uid = create_user(username, pw, full_name, "admin")
        except Exception as e:  # ApiError carries the policy message
            raise click.ClickException(getattr(e, "message", str(e)))
        click.echo(f"Admin user {username} created (id {uid}). Enable two-step login after first sign-in.")

    @app.cli.command("backup-key")
    def backup_key():
        """Print a new encryption key for HMS_BACKUP_KEY."""
        click.echo(bk.new_key())

    @app.cli.command("backup")
    def backup_cmd():
        """Create an encrypted database backup and prune old ones."""
        res = bk.create_backup(current_app.config, require_key=current_app.config["ENV"] == "production")
        if not res["encrypted"]:
            click.secho("WARNING: backup is NOT encrypted (set HMS_BACKUP_KEY)", fg="yellow")
        click.echo(json.dumps(res, indent=2))

    @app.cli.command("verify-backup")
    @click.argument("path")
    def verify_cmd(path):
        """Decrypt a backup and check its integrity."""
        try:
            res = bk.verify_backup(path, current_app.config["BACKUP_KEY"])
        except RuntimeError as e:
            raise click.ClickException(str(e))
        click.echo(json.dumps(res, indent=2))
        if not res["ok"]:
            raise click.ClickException("Backup failed verification")

    @app.cli.command("restore")
    @click.argument("path")
    @click.option("--target", required=True, help="SQLite file path or postgresql:// URL to restore into")
    @click.option("--force", is_flag=True, help="Overwrite an existing SQLite file")
    def restore_cmd(path, target, force):
        """Restore a backup (stop the application first)."""
        try:
            click.echo(json.dumps(bk.restore_backup(path, current_app.config["BACKUP_KEY"], target, force)))
        except RuntimeError as e:
            raise click.ClickException(str(e))

    @app.cli.command("send-reminders")
    @click.option("--date", "day", default=None, help="YYYY-MM-DD (default: tomorrow)")
    def send_reminders_cmd(day):
        """Send WhatsApp appointment reminders (run daily from cron)."""
        from .integrations.whatsapp import send_reminders
        if not current_app.config["WHATSAPP_ENABLED"]:
            raise click.ClickException("WhatsApp is disabled (HMS_WHATSAPP_ENABLED=0)")
        click.echo(json.dumps(send_reminders(date.fromisoformat(day) if day else None)))

    @app.cli.command("check-config")
    def check_config():
        """Show production-readiness warnings for the current configuration."""
        problems = production_problems(current_app.config)
        for level, msg in problems:
            click.secho(f"[{level}] {msg}", fg="red" if level == "ERROR" else "yellow")
        click.echo("OK" if not problems else f"{len(problems)} issue(s)")


def production_problems(c):
    out = []
    if c["SECRET_KEY"] in ("", "change-me-in-production", "change-me") or len(c["SECRET_KEY"]) < 32:
        out.append(("ERROR", "HMS_SECRET_KEY must be a random value of at least 32 characters"))
    if c["SEED_DEMO_DATA"]:
        out.append(("ERROR", "HMS_SEED_DEMO_DATA must be 0 (demo users have known passwords)"))
    if not str(c.get("DATABASE_URL", "")).startswith(("postgres://", "postgresql://")):
        out.append(("WARN", "Use PostgreSQL in production (HMS_DATABASE_URL=postgresql://...)"))
    if not c.get("BACKUP_KEY"):
        out.append(("WARN", "HMS_BACKUP_KEY is not set, backups would be unencrypted"))
    if not c.get("MFA_REQUIRED_ROLES"):
        out.append(("WARN", "Two-step login is optional; set HMS_MFA_REQUIRED_ROLES (e.g. admin,doctor,billing)"))
    if c.get("WHATSAPP_ENABLED"):
        for k in ("VERIFY_TOKEN", "APP_SECRET", "ACCESS_TOKEN", "PHONE_NUMBER_ID"):
            if not c.get(f"WHATSAPP_{k}"):
                out.append(("ERROR", f"HMS_WHATSAPP_{k} is required when WhatsApp is enabled"))
    return out
