from __future__ import annotations

import argparse
import json
from datetime import date

from eryze_os.config import Settings
from eryze_os.services.operator_tools import DEFAULT_SUMMARY_TIMEZONE, generate_daily_summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the EryzeOS daily summary.")
    parser.add_argument("--date", dest="summary_date", help="Summary date in YYYY-MM-DD format.")
    parser.add_argument(
        "--timezone",
        default=DEFAULT_SUMMARY_TIMEZONE,
        help="Timezone name used to determine the summary date.",
    )
    parser.add_argument(
        "--post-to-slack",
        action="store_true",
        help="Post the summary to Slack using SLACK_WEBHOOK_URL.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the full summary payload as JSON.",
    )
    args = parser.parse_args()

    target_date = date.fromisoformat(args.summary_date) if args.summary_date else None
    result = generate_daily_summary(
        Settings(),
        target_date=target_date,
        timezone_name=args.timezone,
        post_to_slack=args.post_to_slack,
    )
    if args.json:
        print(
            json.dumps(
                {
                    "summary_date": result.summary_date,
                    "timezone_name": result.timezone_name,
                    "headline": result.headline,
                    "summary_markdown": result.summary_markdown,
                    "agent_updates": result.agent_updates,
                    "awaiting_feedback_projects": result.awaiting_feedback_projects,
                    "completed_runs": result.completed_runs,
                    "failed_runs": result.failed_runs,
                    "approvals_processed": result.approvals_processed,
                    "posted_to_slack": result.posted_to_slack,
                },
                indent=2,
            )
        )
        return
    print(result.summary_markdown)


if __name__ == "__main__":
    main()
