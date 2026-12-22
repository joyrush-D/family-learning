#!/usr/bin/env python3
"""LaunchAgent compatibility entrypoint for Family Learning v2 Inbox Worker."""
from family_learning.domains.inbox.worker import main, run_once

if __name__ == '__main__':
    raise SystemExit(main())
