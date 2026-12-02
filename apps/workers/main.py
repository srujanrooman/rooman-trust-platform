"""Worker entrypoint: `python -m trust.workers` (this file mirrors it for apps/ discoverability)."""

import sys

from trust.workers.runner import main

if __name__ == "__main__":
    sys.exit(main())
