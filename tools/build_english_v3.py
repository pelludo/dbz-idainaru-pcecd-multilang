#!/usr/bin/env python3
"""
build_english_v3.py - Backward-compatible entrypoint delegating to tools/build.py.
Defaults to English v1.0 (--lang en); forwards any CLI flags such as --lang fr.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import build


def main():
    build.main(sys.argv[1:])


if __name__ == "__main__":
    main()
