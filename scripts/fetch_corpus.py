"""Fetching ladder characters from poe.ninja is switched off.

poe.ninja's API rules (poe.ninja/docs/api, read 2026-11-29) keep the builds / profiles API internal: it is not
available to third-party tools. The corpus in data/corpus that earlier runs saved still works with
scripts/run_corpus.py; new characters have to be added by hand (a PoB code per file) until there is an allowed
source, such as GGG's official API with a registered app.
"""
import sys

if __name__ == "__main__":
    print(__doc__)
    sys.exit(1)
