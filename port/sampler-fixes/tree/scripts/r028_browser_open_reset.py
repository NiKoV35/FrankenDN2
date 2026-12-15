"""R028: clear the sample-browser slot bitset at browser-open so a stale load
no longer aborts the popup.

Two patches:

1. **Popup fix**: redirect open()'s gate-2 call to an appended helper that clears
   the owner's slot-occupancy bitset before running the scan. Root cause: the
   grafted DT2 sample-browser owner singleton keeps a 128-bit slot-occupancy
   bitset at owner+600..612. A sample load sets the slot bits and nothing clears
   them except full owner reconstruction (page re-entry, e.g. MOD->SYN). With any
   bit set relative to the browser's selection index, the gate-2 scan returns
   nonzero and open() aborts. Fix: clear the bitset at browser-open time.

2. **Sample persistence**: preserve the SAMP mirror word (Sound+0x4C,
   parameter slot 28 = sample-ID alias 205) across sample-Machine switches
   (ONESHOT -> WERP). Root cause: the Machine setter at 0x4004CC08 writes the
   new type byte at sound+222 and, when the type changes, runs the mirror-array
   refresh loop (0x4004C30C, sole caller 0x4004CCA6) plus a change notification
   (vtable[0x10]). The refresh rewrites every mirror slot with the new Machine's
   defaults, clearing the preselected sample. Fix: hook the setter's change
   branch (0x4004CC9A), replay the original refresh+notify sequence, and when
   both the old and the new type are sample Machines (5..10), save the SAMP
   mirror word before the refresh and restore it after the refresh and after
   the notification.

NOTE: the expanded-image file is laid out from 0x40000400 (just past the
256-entry ColdFire vector table at 0x40000000..0x400003FF), NOT 0x40000000.
tail.BASE == 0x40000400 and PatchContext.replace() indexes the MAIN region as
address - tail.BASE, so every MAIN-region runtime address is a real
0x40000400-based address (objdump -b binary needs --adjust-vma=0x40000400).
"""
import struct

# Gate-2 scan inside source_browser.open (expanded-main native, R027 ground truth).
GATE2 = 0x400563e2
# The exact open() sequence being redirected (runtime 0x47a93d60):
#   47a93d5c: 2f2a 006c       movel %a2@(108),%sp@-   ; push owner (ctx+108)
#   47a93d60: 4eb9 400563e2   jsr 0x400563e2          ; gate-2(owner)
#   47a93d66: 588f            addql #4,%sp            ; pop owner
PATCH_ADDRESS = 0x47a93d60
PATCH_BEFORE = bytes.fromhex('4eb9400563e2')          # jsr GATE2

# Bitset longword offsets within the owner object (owner+600 = 0x258).
# R021's reconcile reads the same four words as its defer guard.
BITSET_OFFSETS = (600, 604, 608, 612)

# NOTE: the expanded-image file is laid out from 0x40000400 (just past the
# 256-entry ColdFire vector table), NOT 0x40000000. tail.BASE == 0x40000400 and
# PatchContext.replace() indexes the MAIN region as address - tail.BASE, so every
# MAIN-region runtime address below is a real 0x40000400-based address.
#
# Machine-setter change branch (expanded-main native, R027 ground truth):
#   4004cc94: 1142 00de       moveb %d2,%a0@(222)  ; new Machine type -> sound+222
#   4004cc98: b486            cmpl %d6,%d2         ; old type vs new type
#   4004cc9a: 671e            beqs 0x4004ccba      ; unchanged -> skip refresh
#   4004cc9c..0x4004ccb9      refresh sequence: push (0, old, 1, obj); jsr the
#                             mirror-array refresh loop 0x4004c30c; then
#                             vtable[0x10](obj, 0) change notification
#   4004ccba: 4a03            tstb %d3             ; continuation (post-change checks)
SETTER_HOOK = 0x4004CC9A
SETTER_BEFORE = bytes.fromhex('671e42a72f06')      # beqs + clrl %sp@- + movel %d6,%sp@-
SETTER_CONTINUE = 0x4004CCBA
REFRESH_LOOP = 0x4004C30C
# SAMP mirror word: sound+0x4C = mirror slot 28 (sample-ID parameter alias 205).
SAMP_WORD_OFFSET = 76

PERSIST_SOURCE = f'''.text
.global sampler_machine_persist
/* Entered from the Machine setter (0x4004CC9A) in place of "beqs done;
 * clrl %sp@-; movel %d6,%sp@-". Live on entry: d2 = new Machine type, d6 = old
 * type, a0 = Sound (non-null), a2 = the Sound's owner object. The setter saves
 * d2-d6/a2-a4 in its prologue and treats d0/d1/d7/a0/a1 as scratch, so this
 * helper may clobber only those. The original change sequence
 * (0x4004cc9c..0x4004ccb9) is replayed here; when both the old and the new type
 * are sample Machines (5..10) the SAMP mirror word (Sound+0x4C = parameter slot
 * 28, id 205) is saved before the refresh and restored after the refresh and
 * after the notification, so the preselected sample survives a Machine switch. */
sampler_machine_persist:
 cmpl %d6,%d2
 beq.s done
 move.l %d2,%d0
 subi.l #5,%d0
 cmpi.l #5,%d0
 bhi.s plain
 move.l %d6,%d0
 subi.l #5,%d0
 cmpi.l #5,%d0
 bhi.s plain
 tst.l %a0
 beq.s plain
 movew %a0@({SAMP_WORD_OFFSET}),%d7
 move.l %a0,-(%sp)
 clrl %sp@-
 movel %d6,%sp@-
 moveq #1,%d0
 movel %d0,%sp@-
 movel %a2,%sp@-
 jsr {REFRESH_LOOP:#x}
 movel %sp@(16),%a0
 movew %d7,%a0@({SAMP_WORD_OFFSET})
 movea.l (%a2),%a0
 clrl %sp@-
 movel %a2,%sp@-
 movea.l %a0@(16),%a0
 jsr (%a0)
 movel %sp@(24),%a0
 movew %d7,%a0@({SAMP_WORD_OFFSET})
 lea %sp@(28),%sp
 bra.s done
plain:
 clrl %sp@-
 movel %d6,%sp@-
 moveq #1,%d0
 movel %d0,%sp@-
 movel %a2,%sp@-
 jsr {REFRESH_LOOP:#x}
 movea.l (%a2),%a0
 clrl %sp@-
 movel %a2,%sp@-
 movea.l %a0@(16),%a0
 jsr (%a0)
 lea %sp@(24),%sp
done:
 lea %sp@(4),%sp
 jmp {SETTER_CONTINUE:#x}
'''


def apply(ctx):
    clears = '\n'.join(f' clrl %a0@({off})' for off in BITSET_OFFSETS)
    source = f'''.text
.global browser_open_reset
/* Entered from source_browser.open in place of the original gate-2 call.
 * Stack at entry: [return-to-open][owner] (owner pushed by open via
 * movel %a2@(108),%sp@-). Clear the slot-occupancy bitset, then run the
 * original gate-2 scan with owner as its argument. d0 (the gate-2 result)
 * is preserved for open()'s tstb/bnew; the stack is left as open expects
 * so its addql #4,%sp pops the original owner push. */
browser_open_reset:
 movel %sp@(4),%a0
{clears}
 movel %a0,%sp@-
 jsr {GATE2:#x}
 addql #4,%sp
 rts
'''
    helper = ctx.append_asm('browser_open_reset', source)
    # Absolute jsr (4 bytes, same size as the original): bsr.w cannot reach the
    # appended helper ~237 KB away in the runtime reservation.
    ctx.replace(PATCH_ADDRESS, PATCH_BEFORE, b'\x4e\xb9' + struct.pack('>I', helper))
    # Patch 2: sample persistence across sample-Machine switches.
    persist = ctx.append_asm('sampler_machine_persist', PERSIST_SOURCE)
    ctx.replace(SETTER_HOOK, SETTER_BEFORE, b'\x4e\xb9' + struct.pack('>I', persist))

    return dict(entry=hex(helper), gate2=hex(GATE2), patch_address=hex(PATCH_ADDRESS),
                bitset_offsets=[hex(o) for o in BITSET_OFFSETS],
                persist_entry=hex(persist), persist_hook=hex(SETTER_HOOK),
                refresh_loop=hex(REFRESH_LOOP), samp_word_offset=SAMP_WORD_OFFSET,
                behavior='source_browser.open clears the owner slot-occupancy '
                         'bitset (owner+600..612) before the gate-2 scan, then '
                         'runs the unchanged scan; a stale bitset from a sample '
                         'load no longer aborts the popup open.',
                persist_behavior='machine-setter change branch (0x4004CC9A) replays '
                         'the original refresh+notify sequence; when both the old '
                         'and new type are sample Machines (5..10) the SAMP mirror '
                         'word (Sound+0x4C, slot 28 = sample-ID alias 205) is saved '
                         'before the refresh and restored after the refresh and '
                         'after the notification, so the preselected sample survives '
                         'a sample-Machine switch.',
                unchanged=['DSP code', 'Audio buffer ownership', 'SPI control-frame order',
                           'Machine assignment and Sound initialization',
                           'The gate-2 scan itself (0x400563e2) and all its callers',
                           'The busy byte (owner+616) and its wake-waiters path',
                           'The refresh loop (0x4004C30C) and its own body',
                           "The setter's post-change checks (0x4004CCBA onward)",
                           'Non-sampler Machine switches (plain replay, no restore)'],
                limits=['Native replay cannot prove physical UI timing; verify on hardware.',
                        'Persistence covers the mirror word only; a separate '
                        'sound_assign_sample state may also reset (hardware test will reveal).',
                        'Async resets after the wrapped refresh region are not covered.'])