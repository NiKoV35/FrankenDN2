#!/usr/bin/env python3
"""V1.1 icon/separator frame check -- the dt2icons + groupsep contracts,
observed as pixels on the machine browse list.

Walks the browse list on the V1.1 build and on a stock control, capturing the
composed SSD1306 frame at every cursor step, and asserts:

* the DT2 rows (ids 5-10) render the donor glyph art: every expected glyph is
  decoded from the sha-pinned donor planes (ruling: the brief's "baked in"
  patterns are derived here instead -- the Global Constraint that icon plane
  bytes enter the repo only as sha256 pins + build-time injection binds Task
  8, and a runtime derivation from the same pins is the stronger check: it
  also proves the chunk's planes survived injection byte-for-byte); each
  rendered glyph pixel-matches its decode, strictly (every ON pixel on, every
  OFF pixel in the box off);
* rows id 0-4 render exactly what the stock control renders (strict placement
  of the stock's own runtime-decoded art, x-columns equal across images);
* separator lines: the build shows TWO (one DN2->DT2 with donor art below,
  one DT2->MIDI with donor art above and the MIDI glyph below); the stock
  control shows ONE (r028: only in the last step, above MIDI; stock111: in
  every step); no frame ever shows two.

Stock art and donor art decode with the firmware's own geometry (vtable
0x4020650C, h rows x rowWords 16-bit big-endian words, MSB = leftmost pixel,
rendered = pattern & mask), verified against the blitter FUN_401157fc
disassembly. Stock sprite descriptors (0x44647074, 0x44646e10, 0x44647368)
and the dt2icons chunk are RAM-resident: read at runtime, never from the
image file.

Run with the pinned digikit's venv:

    DIGIKIT=<pinned clone> $DIGIKIT/.venv/bin/python -u \
        scripts/emu_v11/icon_frame.py \
        --image ~/IA/build/v1.1-stage/expanded/main-os.bin \
        --stock ~/IA/build/v1.1-controls/sections/section_3_MAIN_OS.bin

Exit: 0 every expectation held; 1 a check failed (the BAD lines say which);
2 environment (boot, list never opened, donor unusable) -- nothing proven.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import struct
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import emu_env  # noqa: E402

# --- geometry / addresses (pinned by the specs and the blitter disassembly) --
VTABLE = 0x4020650C
STOCK_GEOM = {0x44647074: (11, 7), 0x44646E10: (11, 7), 0x44647368: (13, 11)}  # desc VA -> (h, w)
MIDI_DESC = 0x44647368
DT2_IDS = (5, 6, 7, 8, 9, 10)
ID_TO_PLANES = {5: 'oneshot', 6: 'werp', 7: 'werp', 8: 'repitch', 9: 'grid', 10: 'grid'}
CHUNK = emu_env.DT2ICONS_CHUNK
T_OFF = 0x50
RUN_MIN = 32                            # a separator is a long isolated line

# --- list models (thread A) --------------------------------------------------
# stock r028: [0,2,1,3,5,6,7,8,9,10,SEP,4]    (12 items, 11 machines)
# stock 111:  [0,2,1,3,SEP,4]                 (6 items,  5 machines)
# V1.1 build: [0,2,1,3,SEP,5,6,7,8,9,10,SEP,4] (13 items, 11 machines)
# Navigation skips separator items, so a full walk = (machines - 1) DOWN taps.
MODEL_DOWNS = {'r028': 10, 'stock111': 4}
BUILD_DOWNS = 10


def va(v) -> int:
    return int(v, 0) if isinstance(v, str) else int(v)


class Art:
    """A decoded glyph: w x h box, ON pixels as (x, y) with y=0 at the top."""

    def __init__(self, name, w, h, bits):
        self.name, self.w, self.h = name, w, h
        self.bits = frozenset(bits)
        self.first_on = min(self.bits)          # fastest-fail probe cell

    def strict_matches(self, lit, X, Y):
        fx, fy = self.first_on
        if (X + fx, Y + fy) not in lit:
            return False
        for (x, y) in self.bits:
            if (X + x, Y + y) not in lit:
                return False
        for x in range(self.w):
            for y in range(self.h):
                if (x, y) not in self.bits and (X + x, Y + y) in lit:
                    return False
        return True

    def find_all(self, lit):
        return [(X, Y) for Y in range(64 - self.h + 1) for X in range(128 - self.w + 1)
                if self.strict_matches(lit, X, Y)]


def decode_words(pattern: bytes, mask: bytes, w: int, h: int) -> list:
    """pattern & mask: h rows of one 16-bit big-endian word each, MSB leftmost."""
    bits = []
    for r in range(h):
        pw = int.from_bytes(pattern[r * 4:r * 4 + 4], 'big')
        mw = int.from_bytes(mask[r * 4:r * 4 + 4], 'big')
        for x in range(w):
            if (pw >> (15 - x)) & 1 and (mw >> (15 - x)) & 1:
                bits.append((x, r))
    return bits


def decode_descriptor(read, desc_va, name):
    """-> (Art, fields) from a runtime-resident descriptor {vt,h,w,rows,pat,mask,flag}."""
    fields = struct.unpack('>7I', read(desc_va, 28))
    vt, h, w, row_words, pat, mask, flag = fields
    art = Art(name, w, h, decode_words(read(pat, h * row_words * 4),
                                       read(mask, h * row_words * 4), w, h))
    return art, fields


def separator_candidates(lit, min_run=RUN_MIN):
    """Long isolated horizontal lines: (y, x_start, x_len); the row otherwise clean."""
    rows = {}
    for (x, y) in lit:
        rows.setdefault(y, []).append(x)
    cands = []
    for y, xs in sorted(rows.items()):
        xs.sort()
        run_start, run_len = xs[0], 1
        for i in range(1, len(xs) + 1):
            if i < len(xs) and xs[i] == xs[i - 1] + 1:
                run_len += 1
                continue
            if run_len >= min_run and len(xs) == run_len:
                cands.append((y, run_start, run_len))
            if i < len(xs):
                run_start, run_len = xs[i], 1
    return cands


def check(results, name, ok, detail=''):
    results.append((name, ok, detail))
    print(f'{"ok " if ok else "BAD"} {name}' + (f' -- {detail}' if detail else ''), flush=True)
    return ok


# --- the walk -----------------------------------------------------------------

def capture_frame(k, panel, who, label, outdir):
    buf = emu_env.stable_frame(k)
    k.h.png(f'{who}-{label}')
    txt = panel.ascii_art(buf)
    (outdir / f'{who}-{label}.txt').write_text(txt or '')
    lit = {pt for pt, b in panel.lit(buf).items() if b}
    return {'label': label, 'lit': lit, 'seps': separator_candidates(lit)}


def walk(k, arts, n_downs, who, outdir, panel):
    """Open the browse list, clamp to the top, walk DOWN n_downs steps.
    -> [frame dicts with 'placements'], or None if the list never opened."""
    k.h.run(200_000_000)
    k.tap('NO', 60_000_000)

    def probe():
        f = capture_frame(k, panel, who, 'open', outdir)
        hits = sum(len(a.find_all(f['lit'])) for a in arts)
        return f, hits

    f, hits = probe()
    if hits == 0 and not f['seps']:
        k.tap('SYN', 30_000_000)
        k.combo('FUNC', 'SYN')
        f, hits = probe()
        if hits == 0 and not f['seps']:
            return None                          # the list never opened
    for _ in range(15):
        k.tap('UP', 10_000_000)                  # clamp to the first machine
    frames = [capture_frame(k, panel, who, 'step00', outdir)]
    for s in range(1, n_downs + 1):
        k.tap('DOWN', 30_000_000)
        frames.append(capture_frame(k, panel, who, f'step{s:02d}', outdir))
    for fr in frames:
        fr['placements'] = {a.name: a.find_all(fr['lit']) for a in arts}
    k.tap('NO', 60_000_000)                      # close the list
    return frames


# --- main ----------------------------------------------------------------------

def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--image', type=pathlib.Path, required=True,
                   help="the V1.1 build's expanded/main-os.bin (ruling B6 form)")
    p.add_argument('--stock', type=pathlib.Path, required=True,
                   help='the stock control image (section_3_MAIN_OS.bin form)')
    p.add_argument('--stock-model', choices=('r028', 'stock111'), default='r028',
                   help='which stock list the control shows (default: r028)')
    p.add_argument('--donor', type=pathlib.Path,
                   default=pathlib.Path('/Users/nikov/IA/build/v1.1-spike/donor-dt2/section_3_MAIN_OS.bin'),
                   help='the DT2 donor extraction (scratch; optional -- the spec pins bind)')
    p.add_argument('--out', type=pathlib.Path, default=None,
                   help='diagnostics + run-record dir (default: <image dir>/emu_v11/icon-frame)')
    args = p.parse_args()

    image, stock = args.image.resolve(), args.stock.resolve()
    for path, what in ((image, 'image'), (stock, 'stock')):
        if not path.is_file():
            print(f'FAIL: no {what} at {path}', file=sys.stderr)
            return 2
    out = (args.out or image.parent / 'emu_v11' / 'icon-frame').resolve()
    (out / 'build').mkdir(parents=True, exist_ok=True)
    (out / 'stock').mkdir(parents=True, exist_ok=True)
    record = {'script': 'icon_frame.py', 'image': str(image),
              'image_sha256': emu_env.sha256_file(image),
              'stock': str(stock), 'stock_sha256': emu_env.sha256_file(stock),
              'stock_model': args.stock_model}

    spec = json.loads((emu_env.specs_dir() / 'dt2icons.json').read_text())
    pins = {pl['name']: pl['sha256'] for pl in spec['assets']['planes']}
    plane_labels = {n: va(v) for n, v in spec['labels'].items() if n.startswith('plane_')}
    donor_vas = {pl['name']: va(pl['donor_va']) for pl in spec['assets']['planes']}

    # --- the donor reference (ruling: runtime sha-verified derivation) -------
    donor_data = None
    if args.donor.is_file():
        donor_data = args.donor.read_bytes()
        if hashlib.sha256(donor_data).hexdigest() != spec['assets']['donor_sha256']:
            print(f'FAIL: donor {args.donor} does not match its spec pin', file=sys.stderr)
            return 2
        record['donor'] = str(args.donor)
        record['donor_sha256'] = hashlib.sha256(donor_data).hexdigest()
    else:
        print(f'note: donor {args.donor} not found -- deriving expected glyphs from '
              f'the chunk planes against the spec pins alone', flush=True)
        record['donor'] = None

    cfkit = emu_env.import_cfkit()
    from emu import panel

    k = emu_env.boot_kit(cfkit, image, out / 'build')
    h = k.h
    results = []

    # --- chunk integrity at runtime: T table, descriptors, planes ------------
    blob_len = len(bytes.fromhex(spec['code']['blob']))
    chunk = h.r(CHUNK, blob_len)
    t = struct.unpack('>6I', chunk[T_OFF:T_OFF + 24])
    check(results, 'T table: 6 in-chunk descriptor VAs',
          all(CHUNK <= v < CHUNK + blob_len for v in t), ' '.join(f'{v:#x}' for v in t))

    # Per machine id through the runtime T table (T[id-5] IS id's descriptor
    # VA); ids 6/7 and 9/10 share one descriptor each (owner ruling: faithful
    # donor art) -- the old positional DESC_OFFS walk mispaired them and would
    # store repitch's art under werp's key.
    chunk_arts, pairing_ok = {}, True
    for ident in DT2_IDS:
        art, f = decode_descriptor(h.r, t[ident - 5], f'id{ident}')
        check(results, f'descriptor id={ident}: vtable/rowWords/flag',
              (f[0], f[3], f[6]) == (VTABLE, 1, 0), f'got {f}')
        names = {n for n, v in plane_labels.items() if v in (f[4], f[5])}
        want = {f'plane_{ID_TO_PLANES[ident]}_pattern', f'plane_{ID_TO_PLANES[ident]}_mask'}
        pairing_ok &= names == want
        chunk_arts[ID_TO_PLANES[ident]] = art
    check(results, 'descriptor->plane-slot pairing (T[id-5] order)', pairing_ok)

    planes_ok = donor_eq = True
    for name, sha in pins.items():
        slot = h.r(plane_labels[name], emu_env.PLANE_BYTES)
        planes_ok &= hashlib.sha256(slot).hexdigest() == sha
        if donor_data is not None:
            doff = donor_vas[name] - emu_env.IMAGE_BASE
            donor_eq &= slot == donor_data[doff:doff + emu_env.PLANE_BYTES]
    check(results, 'chunk plane slots sha-match the spec pins', planes_ok)
    if donor_data is not None:
        check(results, 'chunk plane slots byte-identical to the donor slices', donor_eq)

    # --- expected glyphs: donor planes when present, chunk planes otherwise --
    if donor_data is not None:
        donor_arts = {}
        for name in sorted(set(ID_TO_PLANES.values())):
            pat = donor_data[donor_vas[f'{name}_pattern'] - emu_env.IMAGE_BASE:][:44]
            msk = donor_data[donor_vas[f'{name}_mask'] - emu_env.IMAGE_BASE:][:44]
            donor_arts[name] = Art(f'donor_{name}', 7, 11, decode_words(pat, msk, 7, 11))
        same = all(chunk_arts[n].bits == donor_arts[n].bits for n in donor_arts)
        check(results, 'chunk decode == donor reference decode (all 4 glyphs)', same)
        arts = list(donor_arts.values())
    else:
        arts = []
        for ident in DT2_IDS:
            a = chunk_arts[ID_TO_PLANES[ident]]
            arts.append(Art(f'donor_{ID_TO_PLANES[ident]}_id{ident}', a.w, a.h, a.bits))

    # --- stock art, decoded at runtime from this image's own descriptors -----
    stock_arts = {}
    for desc_va, geom in STOCK_GEOM.items():
        try:
            art, f = decode_descriptor(h.r, desc_va, f'stock_{desc_va:#x}')
        except Exception as exc:                                  # noqa: BLE001
            check(results, f'stock descriptor {desc_va:#x} decodable', False, str(exc))
            continue
        check(results, f'stock descriptor {desc_va:#x}: vtable/rowWords/flag/geometry',
              (f[0], f[3], f[6], art.h, art.w) == (VTABLE, 1, 0, geom[0], geom[1]),
              f'got fields {f}, art {art.w}x{art.h}, want geometry {geom}')
        stock_arts[desc_va] = art
    stock_art_list = [stock_arts[d] for d in (0x44647074, 0x44646E10, MIDI_DESC) if d in stock_arts]
    midi_art = stock_arts.get(MIDI_DESC)

    # --- walk the build -------------------------------------------------------
    bframes = walk(k, arts + stock_art_list, BUILD_DOWNS, 'build', out / 'build', panel)
    if bframes is None:
        print('FAIL: the machine list never opened on the build image', file=sys.stderr)
        return 2
    record['build_steps'] = len(bframes)

    # --- walk the stock control ------------------------------------------------
    k2 = emu_env.boot_kit(cfkit, stock, out / 'stock')
    h2 = k2.h
    stock_arts2 = {}
    for desc_va in STOCK_GEOM:
        try:
            art, _ = decode_descriptor(h2.r, desc_va, f'stock2_{desc_va:#x}')
        except Exception:                                          # noqa: BLE001
            continue
        stock_arts2[desc_va] = art
    same_art = stock_arts2 and all(stock_arts2[d].bits == stock_arts[d].bits
                                   for d in stock_arts if d in stock_arts2)
    check(results, 'stock art identical between build and control images', bool(same_art))
    sframes = walk(k2, stock_art_list, MODEL_DOWNS[args.stock_model], 'stock', out / 'stock', panel)
    if sframes is None:
        print('FAIL: the machine list never opened on the stock control', file=sys.stderr)
        return 2
    record['stock_steps'] = len(sframes)

    # --- separator + glyph assertions -------------------------------------------
    def placed(fr, art):
        return fr['placements'].get(art.name, [])

    b_top, b_final = bframes[0], bframes[-1]
    check(results, 'build: no frame shows two separators',
          all(len(fr['seps']) <= 1 for fr in bframes))
    check(results, 'build: top frame shows exactly 1 separator',
          len(b_top['seps']) == 1, f'{b_top["seps"]}')
    check(results, 'build: final frame shows exactly 1 separator',
          len(b_final['seps']) == 1, f'{b_final["seps"]}')
    if b_top['seps'] and arts:
        y = b_top['seps'][0][0]
        below = [a.name for a in arts if any(p[1] > y for p in placed(b_top, a))]
        check(results, 'build: donor art below the top separator', bool(below), ','.join(below))
    if b_final['seps'] and arts and midi_art:
        y = b_final['seps'][0][0]
        above = [a.name for a in arts if any(p[1] < y for p in placed(b_final, a))]
        check(results, 'build: donor art above the final separator', bool(above), ','.join(above))
        check(results, 'build: MIDI art below the final separator',
              any(0 < p[1] - y <= 16 for p in placed(b_final, midi_art)), '')
    for a in arts:
        total = sum(len(placed(fr, a)) for fr in bframes)
        check(results, f'build: donor glyph {a.name} rendered at least once', total >= 1, f'{total} placement(s)')
        s_total = sum(len(placed(fr, a)) for fr in sframes)
        check(results, f'control: donor glyph {a.name} never rendered', s_total == 0, f'{s_total}')

    # id 0-4 rows: strict placements of the stock art in both walks, x-columns equal
    for a in stock_art_list:
        bx = {p[0] for fr in bframes for p in placed(fr, a)}
        sx = {p[0] for fr in sframes for p in placed(fr, a)}
        check(results, f'control: stock art {a.name} ({a.w}x{a.h}) rendered in both walks '
                       f'with equal x-columns', bool(bx) and bx == sx,
              f'build {sorted(bx)} vs stock {sorted(sx)}')

    # the control's own separator story
    s_top, s_final = sframes[0], sframes[-1]
    if args.stock_model == 'r028':
        check(results, 'control r028: no separator in the top frame',
              not s_top['seps'], f'{s_top["seps"]}')
        check(results, 'control r028: exactly 1 separator in the final frame',
              len(s_final['seps']) == 1, f'{s_final["seps"]}')
        if s_final['seps'] and midi_art:
            y = s_final['seps'][0][0]
            check(results, 'control r028: MIDI art below its separator',
                  any(0 < p[1] - y <= 16 for p in placed(s_final, midi_art)), '')
    else:
        check(results, 'control stock111: exactly 1 separator in every frame',
              all(len(fr['seps']) == 1 for fr in sframes), '')
        if s_top['seps'] and midi_art:
            y = s_top['seps'][0][0]
            check(results, 'control stock111: MIDI art below its separator',
                  any(0 < p[1] - y <= 16 for p in placed(s_top, midi_art)), '')

    bad = [n for n, ok, _ in results if not ok]
    record['checks'] = [{'name': n, 'ok': ok, 'detail': d} for n, ok, d in results]
    record['exit'] = 1 if bad else 0
    emu_env.write_run_record(out, record)
    if bad:
        print(f'icon_frame: FAIL ({len(bad)} of {len(results)} checks)')
        return 1
    print(f'icon_frame: PASS ({len(results)} checks; '
          f'{len(bframes)}+{len(sframes)} frames captured under {out})')
    return 0


if __name__ == '__main__':
    sys.exit(main())