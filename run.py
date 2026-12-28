"""Starts the server from any folder: python run.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from waw_map_mcp.server import main  # noqa: E402

main()
