"""Command line: create users and run the server.

helpdesk create-user "Anna Agent" agent
helpdesk serve --port 8000
"""

from __future__ import annotations

import argparse
import sys

from .db import Database, make_engine
from .models import Role
from .service import create_user


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="helpdesk")
    sub = parser.add_subparsers(dest="command", required=True)

    cu = sub.add_parser("create-user", help="create a user and print its API key once")
    cu.add_argument("name")
    cu.add_argument("role", choices=[r.value for r in Role])

    sv = sub.add_parser("serve", help="run the API with uvicorn")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)

    if args.command == "create-user":
        db = Database(make_engine())
        session = next(db.session())
        user, key = create_user(session, args.name, Role(args.role))
        print(f"created {user.role.value} #{user.id} {user.name}")
        print(f"API key (shown once): {key}")
        return 0

    import uvicorn  # imported lazily so tests do not need it

    from .app import create_app

    uvicorn.run(create_app(), host=args.host, port=args.port)
    return 0  # pragma: no cover


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
