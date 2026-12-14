"""Entry point of the musectl bundle: ``musectl mcp run`` with the arguments given."""

import sys

from musectl.cli import main

if __name__ == "__main__":
    sys.argv[1:1] = ["mcp", "run"]
    sys.exit(main())
