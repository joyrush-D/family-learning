#!/usr/bin/env python3
"""Compatibility entrypoint for WeChat/QQ Collector client."""
from family_learning.domains.inbox.wechat import *  # noqa: F401,F403
from family_learning.domains.inbox.wechat import main

if __name__ == '__main__':
    raise SystemExit(main())
