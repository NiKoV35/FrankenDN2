"""Build R028 from R027; clear the sample-browser bitset at browser-open."""
import argparse
from pathlib import Path

import build_dn2_audit_fixes_r015 as revision

ROOT = revision.tail.ROOT


class PatchContext(revision.PatchContext):
    parent_build = 'R027'
    parent_flat = '779d7f396a4eea26cc5cbac84e13c127cae127de76811ed370da7a083877d824'
    parent_staged = '6117176f393840da29454cf5bbe4ece964f7d1716701d39644d4b13cc90a6982'
    parent_runtime = 'c2467fab321661dc12d08140f2a34f87e414f08b3c8d919358968fd26e6f3da0'


def verify_projection(expanded, doc):
    return revision.verify_parent_projection(expanded, doc, 'R028', 'browser_open_reset_r028',
                                             PatchContext.parent_flat)


def build(parent, out):
    import r028_browser_open_reset
    revision.build_revision(parent, out, PatchContext, 'R028', 'browser_open_reset_r028',
                            (r028_browser_open_reset,))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parent', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    build(args.parent, args.out)