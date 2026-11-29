"""Compatibility entry point for Scan Nodes.command."""
import sys

from ai_connectivity_lab import engine

if __name__ == '__main__':
    sys.exit(engine.legacy_main())
sys.modules[__name__] = engine
