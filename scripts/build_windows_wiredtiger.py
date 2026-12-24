#!/usr/bin/env python3
"""Compatibility entry point; all platforms now use the same source builder."""

import sys

from build_wiredtiger import main


if __name__ == "__main__":
    sys.exit(main())
