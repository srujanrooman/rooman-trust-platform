"""One-shot job: wait for object storage, then create the quarantine and released buckets.

Doubles as the readiness gate for storage in Compose (the minimal MinIO image has no shell
or curl for a container healthcheck).
"""

from __future__ import annotations

import logging
import sys
import time

from trust.shared.logging import configure_logging
from trust.shared.storage import ObjectStore

log = logging.getLogger("trust.storage_init")


def main(timeout_seconds: int = 90) -> int:
    configure_logging()
    store = ObjectStore()
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            for bucket in (store.quarantine, store.released):
                store.ensure_bucket(bucket)
            log.info("buckets ready")
            return 0
        except Exception as exc:  # noqa: BLE001 - storage may still be starting
            if time.monotonic() > deadline:
                log.error("object storage not ready: %s", type(exc).__name__)
                return 1
            time.sleep(2)


if __name__ == "__main__":
    sys.exit(main())
