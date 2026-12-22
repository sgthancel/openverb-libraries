"""Load an explicitly trusted Python host configuration and start MCP over stdio."""

import argparse
import asyncio
from contextlib import redirect_stdout
from pathlib import Path
import runpy
import sys

from . import start_openverb_stdio


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path,
                        help="Trusted Python file exporting an MCP_OPTIONS dictionary")
    args = parser.parse_args()
    try:
        with redirect_stdout(sys.stderr):
            options = runpy.run_path(str(args.config.resolve()))["MCP_OPTIONS"]
        if not isinstance(options, dict):
            raise TypeError("MCP_OPTIONS must be a dictionary.")
        asyncio.run(start_openverb_stdio(**options))
    except Exception as error:
        print(f"OpenVerb MCP could not start: {type(error).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
