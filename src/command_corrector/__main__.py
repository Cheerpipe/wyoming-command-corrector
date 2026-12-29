"""The entrance. The health check goes first because it has to be light."""

import asyncio
import os
import sys


def main() -> int:
    if sys.argv[1:] == ["health"]:
        from .health import is_healthy

        return 0 if asyncio.run(is_healthy(os.environ.get("URI", ""))) else 1
    from .cli import main as command_line

    return command_line()


if __name__ == "__main__":
    sys.exit(main())
