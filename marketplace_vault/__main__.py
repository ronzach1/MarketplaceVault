import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .demo import run_scenario


def main():
    parser = argparse.ArgumentParser(prog="python -m marketplace_vault")
    subcommands = parser.add_subparsers(dest="command", required=True)
    scenario = subcommands.add_parser("scenario", help="Run the complete synthetic scenario")
    scenario.add_argument("--data-dir", type=Path, help="Retain scenario data in a new directory")
    desktop = subcommands.add_parser("desktop", help="Open the local Inventory Manager")
    desktop.add_argument("--data-dir", type=Path, default=Path(".demo/desktop"))
    args = parser.parse_args()
    if args.command == "desktop":
        from .desktop import run
        run(args.data_dir)
    elif args.data_dir:
        args.data_dir.mkdir(parents=True, exist_ok=False)
        print(json.dumps(run_scenario(args.data_dir), indent=2))
    else:
        with TemporaryDirectory(prefix="marketplace-vault-") as directory:
            print(json.dumps(run_scenario(Path(directory)), indent=2))


if __name__ == "__main__":
    main()
