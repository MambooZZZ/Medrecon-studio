"""Allow `python -m medrecon_engine` invocation."""

import sys

from medrecon_engine.cli import main

if __name__ == "__main__":
    sys.exit(main())
