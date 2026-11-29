"""Compatibility entry point for the streamed JSON Lines scanner."""
import sys

from ai_connectivity_lab import probes

if __name__ == '__main__':
    sys.exit(probes.main())
sys.modules[__name__] = probes
