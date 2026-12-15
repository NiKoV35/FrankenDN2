#!/usr/bin/env python3
"""R028: +12 dB default sample-Machine track playback gain (DSP-only, section_7).

The per-voice sample gain is the DSP LEVEL block (``oneshot-live-level-20261008``),
relocated from L1 to L2 (load ``0x200EBAD0`` / SW ``0xBF5D68``, 384 B) by
``dsp_l1_code_fix``. Its gain is ``min((raw/32768)^2, 1.0)`` taken from the voice's
sample-level parameter (slot 34), applied before the native DN2 AMP, with a
32-sample ramp from the retained previous gain. The library-preview path bypasses
this block, so a loaded sample played about 12 dB below its preview.

Three same-size 16-bit immediates change the curve to ``min((raw/16384)^2, 4.0)``:
the FLOAT exponent -15 -> -14 (x4) and both clamp constants 1.0 -> 4.0 -- the
target ceiling and the prev-gain ramp-start clamp, so the ramp stays click-free at
the new ceiling. Net effect: a uniform +12 dB across the whole parameter range for
all six sample Machines, squared curve preserved.

The block was relocated L1 -> L2; the original L1 copy is retained but
unreferenced, so the LIVE copy -- the boot-stream block whose payload targets
``0x200EBAD0`` -- is the one patched. The ``PARENT_SHA`` check pins the input to the
reviewed R025 right-gate DSP, so the file offsets below are exact; each edit also
asserts its old word before writing, and the result is checked against the reviewed
R028 DSP identity.

Hardware-verified 2026-12-15 (owner). Static checks: bootblocks unchanged, hwrules
0 new, encodecheck no new deviations; a bit-exact model confirms ratio == 4.0 for
every raw value 0..65535.
"""
import argparse
import hashlib
import json
from pathlib import Path

# Reviewed identities: the R025 right-gate DSP this patch is derived from, and the
# resulting R028 DSP. Pinning both makes the fixed offsets below provably exact.
PARENT_SHA = '1b858714c2ef1322bdfa44b7c8ce2fff14204967a1845e6f81c4b019a52d724f'
OUTPUT_SHA = 'ae315fc0fed651bd7f42cd130aeee0550a9ebe6ce24f813e6f1aa0a3f177e39f'

# (file offset, expected old 16-bit LE word, new 16-bit LE word, note) within the
# relocated LEVEL block. Offsets are exact for PARENT_SHA; old words are asserted.
PATCHES = (
    (0x18C000, 0x3F80, 0x4080, 'prev-gain ramp clamp 1.0 -> 4.0 (F4 = MIN(F4, F0))'),
    (0x18C048, 0xFFF1, 0xFFF2, 'FLOAT exponent -15 -> -14 (F2 = FLOAT R2 BY R0), gain x4'),
    (0x18C052, 0x3F80, 0x4080, 'target clamp 1.0 -> 4.0 (F2 = MIN(F2, F0))'),
)


def build(parent, out):
    raw = bytearray(parent.read_bytes())
    if hashlib.sha256(bytes(raw)).hexdigest() != PARENT_SHA:
        raise ValueError('wrong parent DSP; expected the R025 right-gate section_7')
    for offset, old, new, note in PATCHES:
        word = int.from_bytes(raw[offset:offset + 2], 'little')
        if word != old:
            raise ValueError(f'unexpected 0x{word:04x} at 0x{offset:x}; '
                             f'expected 0x{old:04x} ({note})')
        raw[offset:offset + 2] = new.to_bytes(2, 'little')
    result = bytes(raw)
    if hashlib.sha256(result).hexdigest() != OUTPUT_SHA:
        raise ValueError('patched DSP differs from the reviewed R028 identity')
    out.mkdir(parents=True, exist_ok=True)
    (out / 'section_7.bin').write_bytes(result)
    receipt = {
        'section7_sha256': hashlib.sha256(result).hexdigest(),
        'baseline_sha256': PARENT_SHA,
        'change': 'r028_sample_gain: +12 dB default sample-Machine track playback',
        'level_block': {'load_address': '0x200EBAD0', 'sw_address': '0xBF5D68', 'bytes': 384},
        'patches': [{'offset': f'0x{o:x}', 'old': f'0x{old:04x}', 'new': f'0x{new:04x}',
                     'note': n} for o, old, new, n in PATCHES],
    }
    (out / 'build-receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt['section7_sha256']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('parent', type=Path, help='R025 section_7.bin (right-gate DSP)')
    parser.add_argument('out', type=Path, help='output directory for section_7.bin + receipt')
    args = parser.parse_args()
    print(build(args.parent, args.out))