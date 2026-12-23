#!/usr/bin/env python3
"""A/B Test Experiment Manager — entry point.

Usage:  python main.py --help
        python main.py demo
"""

from abtest.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
