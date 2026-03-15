#!/usr/bin/env python3
"""
Manual pipeline trigger for testing / backfills.

Usage:
    python scripts/run_pipeline_once.py --child-id 1
    python scripts/run_pipeline_once.py --child-id 1 --date 2026-02-23
    python scripts/run_pipeline_once.py --child-id 1 --dry-run
    python scripts/run_pipeline_once.py --all
    python scripts/run_pipeline_once.py --all --date 2026-02-20
"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

# Ensure project root is on sys.path when run directly
sys.path.insert(0, str(Path(__file__).parent.parent))

from kidsnews.pipeline.runner import PipelineRunner
from kidsnews.utils.logging import setup_logging


def main() -> None:
    setup_logging()

    parser = argparse.ArgumentParser(description="Run the KidsNews pipeline manually.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--child-id", type=int, metavar="ID",
                       help="Run pipeline for a specific child ID")
    group.add_argument("--all", action="store_true",
                       help="Run pipeline for all active children")
    parser.add_argument(
        "--date",
        default=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        help="Target date in YYYY-MM-DD format (default: today UTC)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Generate the brief and podcast but skip sending the email",
    )
    parser.add_argument(
        "--force", action="store_true",
        help="Delete and regenerate an existing delivery for this date",
    )
    args = parser.parse_args()

    runner = PipelineRunner(dry_run=args.dry_run, force=args.force)

    if args.all:
        deliveries = runner.run_all_active_children(args.date)
        print(f"\nProcessed {len(deliveries)} delivery/deliveries for {args.date}:\n")
        for d in deliveries:
            print(f"  child={d.child_id:<4} status={d.status:<12} "
                  f"{'ERROR: ' + d.error_message if d.error_message else ''}")
    else:
        delivery = runner.run_for_child(args.child_id, args.date)
        print(f"\nchild={delivery.child_id}  date={delivery.delivery_date}  "
              f"status={delivery.status}")

        if delivery.brief_text:
            print("\n──── BRIEF (first 500 chars) ────")
            print(delivery.brief_text[:500])
            if len(delivery.brief_text) > 500:
                print("... [truncated]")

        if delivery.audio_file_path:
            print(f"\nAudio saved: {delivery.audio_file_path}")

        if delivery.status == "failed":
            print(f"\nERROR: {delivery.error_message}", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
