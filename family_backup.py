#!/usr/bin/env python3
"""LaunchAgent compatibility entrypoint for Family Learning v2 Verified Backup."""
from family_learning.core.backup import *  # noqa: F401,F403
from family_learning.core.backup import main

if __name__ == '__main__':
    raise SystemExit(main())
