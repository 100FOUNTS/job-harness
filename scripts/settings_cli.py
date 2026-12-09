"""Set the local harness agent mode. Guided is the default."""
import argparse

from panel_review import write_setting


def main() -> None:
    parser = argparse.ArgumentParser(prog="job settings", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    set_parser = commands.add_parser("set", help="set a local harness setting")
    set_parser.add_argument("key", choices=("agent_mode",))
    set_parser.add_argument("value", type=str.lower, choices=("guided", "developer"))
    args = parser.parse_args()
    write_setting(args.key, args.value)
    print(f"agent_mode set to {args.value}")


if __name__ == "__main__":
    main()
