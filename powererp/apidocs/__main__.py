"""Write (or check) the copies of the API documentation in a folder (docs/api, decision 0036):

    python -m powererp.apidocs export docs/api            writes openapi.json and the Postman environment
    python -m powererp.apidocs export docs/api --check    exit 1 when a committed copy differs from the code
    python -m powererp.apidocs export <folder> --postman-collection   also writes the Postman collection (not
                                                                      committed: about 1 MB, generated)

It needs no database: the routes are read from powererp.factory.routes_app (the modules registered without their
start-up work), so it never connects, migrates nor seeds. tests/test_apidocs.py runs the same check.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m powererp.apidocs")
    sub = parser.add_subparsers(dest="command", required=True)
    export = sub.add_parser("export", help="write the OpenAPI document and the Postman environment")
    export.add_argument("folder", type=Path)
    export.add_argument("--check", action="store_true", help="only compare with the files of the folder")
    export.add_argument("--postman-collection", action="store_true", help="also write the Postman collection")
    args = parser.parse_args(argv)

    from powererp.factory import routes_app

    from . import COMMITTED, FILES, build_all, counts, dumps

    docs = build_all(routes_app())
    kinds = [*COMMITTED, *(["collection"] if args.postman_collection and not args.check else [])]
    stale = []
    for kind in kinds:
        path = args.folder / FILES[kind]
        if args.check:
            current = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
            if current != docs[kind]:
                stale.append(str(path))
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dumps(docs[kind]), encoding="utf-8", newline="\n")
    per_group = ", ".join(f"{g}: {n}" for g, n in counts(docs["openapi"]).items())
    if stale:
        print("Out of date (run python -m powererp.apidocs export " + str(args.folder) + "): " + ", ".join(stale))
        return 1
    print(("Up to date" if args.check else f"Written to {args.folder}") + f" ({per_group} operations)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
