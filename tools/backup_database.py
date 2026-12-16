#!/usr/bin/env python
"""Back up and restore the TeslaMate PostgreSQL database."""

import argparse
import datetime
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config


class BackupError(Exception):
    pass


def _tool_path(name):
    path = shutil.which(name)
    if path is None:
        raise BackupError(
            "{} was not found. Install PostgreSQL client tools and add their bin directory to PATH.".format(name)
        )
    return path


def _connection_environment():
    env = os.environ.copy()
    if config.db.ssl:
        env["PGSSLMODE"] = "require"
    return env


def _run(command, env, quiet=False):
    try:
        result = subprocess.run(
            command,
            env=env,
            stdout=subprocess.DEVNULL if quiet else None,
            stderr=subprocess.PIPE if quiet else None,
            check=False,
        )
    except OSError as exc:
        raise BackupError("Could not run {}: {}".format(command[0], exc))

    if result.returncode:
        details = ""
        if result.stderr:
            details = result.stderr.decode("utf-8", "replace").strip()
        message = "{} exited with status {}".format(Path(command[0]).name, result.returncode)
        if details:
            message = "{}: {}".format(message, details)
        raise BackupError(message)
    return result


def _connection_arguments(user):
    return [
        "--host",
        config.db.host,
        "--port",
        str(config.db.port),
        "--username",
        user,
        "--password",
    ]


def _verify_archive(pg_restore, archive, env):
    _run([pg_restore, "--list", str(archive)], env, quiet=True)


def backup(args):
    pg_dump = _tool_path("pg_dump")
    pg_restore = _tool_path("pg_restore")
    output_dir = Path(args.output_dir).expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)

    safe_database_name = re.sub(r"[^A-Za-z0-9_.-]", "_", config.db.database)
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    archive = (output_dir / "{}_{}.dump".format(safe_database_name, timestamp)).resolve()
    env = _connection_environment()

    print("Backing up {} at {}:{} as {}".format(
        config.db.database, config.db.host, config.db.port, args.user
    ))
    print("Enter the database password when prompted.")
    command = [
        pg_dump,
    ] + _connection_arguments(args.user) + [
        "--dbname",
        config.db.database,
        "--format",
        "custom",
        "--file",
        str(archive),
    ]

    try:
        _run(command, env)
        _verify_archive(pg_restore, archive, env)
    except BackupError:
        if archive.exists():
            archive.unlink()
        raise

    print("Backup completed: {}".format(archive))
    print("File size: {:.2f} MB".format(archive.stat().st_size / (1024.0 * 1024.0)))


def restore(args):
    pg_restore = _tool_path("pg_restore")
    createdb = _tool_path("createdb")
    archive = Path(args.archive).expanduser().resolve()
    if not archive.is_file():
        raise BackupError("Backup file does not exist: {}".format(archive))
    if not args.database.strip():
        raise BackupError("Target database name cannot be empty.")

    env = _connection_environment()
    _verify_archive(pg_restore, archive, env)

    print("Creating empty database {} as {}".format(args.database, args.user))
    create_command = [
        createdb,
    ] + _connection_arguments(args.user) + [
        "--maintenance-db",
        "postgres",
        "--template",
        "template0",
        args.database,
    ]
    _run(create_command, env)

    print("Enter the database password again when prompted.")
    restore_command = [
        pg_restore,
    ] + _connection_arguments(args.user) + [
        "--dbname",
        args.database,
        "--exit-on-error",
        "--verbose",
        str(archive),
    ]
    try:
        _run(restore_command, env)
    except BackupError as exc:
        raise BackupError(
            "{}. The newly created target database may be partially restored; "
            "drop it before retrying.".format(exc)
        )

    print("Restore completed into database: {}".format(args.database))


def build_parser():
    parser = argparse.ArgumentParser(
        description="Back up or restore the TeslaMate PostgreSQL database."
    )
    subparsers = parser.add_subparsers(dest="action")

    backup_parser = subparsers.add_parser("backup", help="create a compressed database backup")
    backup_parser.add_argument(
        "--output-dir",
        default=str(Path.home() / "teslamate-backups"),
        help="backup directory (default: ~/teslamate-backups)",
    )
    backup_parser.add_argument(
        "--user",
        default=config.db.user,
        help="database user with permission to read all objects",
    )
    backup_parser.set_defaults(handler=backup)

    restore_parser = subparsers.add_parser("restore", help="restore a backup into a new database")
    restore_parser.add_argument("archive", help="path to a custom-format .dump backup")
    restore_parser.add_argument(
        "--database",
        required=True,
        help="name for the new target database; it must not already exist",
    )
    restore_parser.add_argument(
        "--user",
        default=config.db.user,
        help="database user with permission to create and restore databases",
    )
    restore_parser.set_defaults(handler=restore)
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    if not args.action:
        parser.print_help()
        return 2

    try:
        args.handler(args)
    except (BackupError, OSError) as exc:
        print("Error: {}".format(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
