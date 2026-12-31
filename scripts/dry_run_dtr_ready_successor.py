#!/usr/bin/env python3
"""Read only: compare exact inert R4 registration draft with actual staged queue."""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from src.modules.daily_tender_run.soap_discovery.ready_successor_scheduler import (
    dry_registration,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-registration", action="store_true", required=True)
    for name in (
        "preview",
        "old-home",
        "old-queue",
        "proposal",
        "stage",
        "future-home",
    ):
        parser.add_argument("--" + name, type=Path, required=True)
    a = parser.parse_args()
    print(
        json.dumps(
            dry_registration(
                a.preview,
                a.old_home,
                a.old_queue,
                a.proposal,
                a.stage,
                a.future_home,
                now=datetime.now(UTC),
            ),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
