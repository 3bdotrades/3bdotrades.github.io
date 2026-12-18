"""Rebuild and reconcile two independent offline simulations.

Run with the local research Python environment and -B. No broker, journal,
publisher or relay is required. Inputs are located by review_inputs.py.
"""
import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = ('five', 'perps', 'sensitivity', 'five_sensitivity', 'downside')


def run(*args):
    return subprocess.run([sys.executable, '-B', *args], check=True, cwd=HERE.parent)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--write', action='store_true', help='Rebuild published JSON locally before testing.')
    opts = p.parse_args()
    if opts.write:
        for key in SCRIPTS:
            print(f'Rebuilding {key}', flush=True)
            run(HERE / f'review_{key}.py', '--write')
        run(HERE / 'export_independent_ledgers.py', HERE.parent / 'data', '--perps-only')
    for name in ('five', 'perps'):
        run(HERE / f'test_review_{name}.py')
    subprocess.run(['node', '--test', str(HERE / 'test_review_results.cjs')], check=True, cwd=HERE.parent)
