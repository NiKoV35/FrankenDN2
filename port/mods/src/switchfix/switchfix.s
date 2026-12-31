	.text
	.global switchfix_hook
/* switchfix -- V1.6 sample->native Machine-switch display fix.
 *
 * Bug: switching a track from a sample-based Machine (ids 5..10) to a
 * native one (ids 0..3) leaves the UI page-view list (boot singleton
 * parent 0x44670630) with the seven real views CLOSED (+0x17=1) and the
 * stale machine-menu view OPEN + current (parent+0x1c), so the page keeps
 * drawing the now-closed real view -> blank parameters, chrome intact,
 * until a page round trip runs the stock prune. The Machine setter's
 * change branch performs zero list operations. Root cause pinned + fix
 * shape proven in the emulator 2026-12-31; design:
 * docs/superpowers/specs/2026-12-31-v1.6-switching-machines-design.md.
 *
 * Delivery (Task 1 ruling -- the design's 0x4004CCA6 site is dead code on
 * the stage target and its bsr encoding is out of range): the Machine
 * setter FUN_4004CC08's change path enters the R028 sampler_machine_persist
 * graft at 0x4004CC9A (jsr 0x47ACFD68). This hook replaces that jsr's
 * target:
 *     0x4004CC9A:  4eb9467f0000   jsr switchfix_hook   (6 B,
 *                                    was 4eb947acfd68 = jsr 0x47ACFD68)
 * The hook replays, at switch time, exactly what the page round trip does
 * with stock code -- mark the stale current entry removable
 * (entry+0x30 := 1) and run the stock prune FUN_4011DA00(parent), which
 * drops it and rebuilds (current re-selected via vtable[0x24], all real
 * views reopened) -- then tail-jumps to the graft, which runs the stock
 * change path (refresh + notify) unchanged. Prune-first ordering is the
 * design's choice; settled by the Task 11 twin test.
 *
 * Register contract (sampler_machine_persist.S header -- authoritative):
 * the setter saves d2-d6/a2-a4 in its prologue and treats d0/d1/d7/a0/a1
 * as scratch across the 0x4004CC9A call. This hook clobbers only
 * d0/d1/d7/a0/a1 and preserves d2-d6/a2-a4. a0 (the Sound) is read by the
 * graft at entry, so it is saved on the stack across the prune (the prune
 * preserves d2-d6/a2-fp but treats d0/d1/a0/a1 as scratch) and restored
 * before the jmp. On every path the stack is balanced and the graft is
 * entered with sp -> [0x4004CCA0], exactly as the stock jsr at
 * 0x4004CC9A leaves it; the graft consumes that address and jmps
 * 0x4004CCBA (it never returns through the change-path body).
 *
 * Condition: old (d6) >= 5 && new (d2) < 5 -- sample->native only.
 * Machine ids: native 0..3, id 4 non-selectable, samples 5..10. Every
 * other direction -- and every guard mismatch -- falls straight through
 * to the graft with the list untouched (native->native, sample->sample,
 * native->sample keep stock behaviour exactly).
 *
 * List structure (probe-proven, ~/IA/build/v16-debug/probe_fix.py):
 *   parent+0x14 = list head; sentinel node = the head field's own address
 *   (parent+0x14); parent+0x1c = current node; node+0 = next node;
 *   node+8 = entry object; entry+0x17 open/close, entry+0x2c owner
 *   (= parent), entry+0x30 stale/removable byte.
 *
 * Assembly notes (binutils 2.43.1, -mcpu=5475): dbra is rejected, so the
 * walk cap uses subq+bne; cmpi.l #imm,(mem) is rejected, so the owner
 * check compares through a register; and `$NN` is NOT a hex prefix in
 * this AT&T config (it evaluates to 0) -- all displacements/immediates
 * use 0xNN or decimal. Every constant below is verified by the builder's
 * dual-decoder round-trip.
 */

/* Provenance: addresses verified in Ghidra against the 1.11 section
 * (57b06a79...) and re-verified live in the ColdFire emulator on the
 * r028/v14/v15 twins (identical on all three -- a base-layer bug, not
 * introduced by any mod). Parent-anchor stability across the twins:
 * ~/IA/build/v16-debug/probe_parent.py, 2026-12-31. */
	.equ PARENT,   0x44670630	/* page-view list parent singleton    */
	.equ SENTINEL, PARENT + 0x14	/* list sentinel = head field's address */
	.equ PRUNE,    0x4011DA00	/* FUN_4011DA00(parent): drop +0x30   */
					/*   entries, rebuild, self-locking   */
	.equ GRAFT,    0x47ACFD68	/* R028 sampler_machine_persist     */
					/*   setter hook (runtime region)    */
	.equ RAM_LO,   0x44000000	/* plausible in-RAM pointer range   */
	.equ RAM_HI,   0x48000000
	.equ MAXNODES, 16		/* walk cap (design section The fix) */

switchfix_hook:
	cmpi.l #5, %d2		/* new >= 5 (a sample Machine)?        */
	bge.s .Lpass		/*   yes -> not sample->native, pass   */
	cmpi.l #5, %d6		/* old >= 5 (was a sample)?            */
	blt.s .Lpass		/*   no  -> not sample->native, pass   */

/* --- sample->native: mark the stale current entry removable + prune --- */
	move.l %a0, -(%sp)		/* save Sound (graft reads a0 at entry) */
	lea    PARENT, %a0		/* a0 = parent                       */
	move.l 0x1C(%a0), %d0	/* d0 = current node (parent+0x1c)     */
	movea.l 0x14(%a0), %a1	/* a1 = head (parent+0x14), walk cursor */
	moveq  #MAXNODES, %d7	/* walk cap                             */
.Lwalk:
	move.l %a1, %d1		/* d1 = node                           */
	cmpi.l #RAM_LO, %d1		/* node a plausible in-RAM pointer?   */
	blt.s  .Lrestore		/*   no  -> refuse: anchor not as proved */
	cmpi.l #RAM_HI, %d1
	bge.s  .Lrestore
	cmp.l  %d0, %d1		/* node == current?                   */
	beq.s  .Lfound
	cmpi.l #SENTINEL, %d1	/* node == sentinel -> current not in list */
	beq.s  .Lrestore
	movea.l (%a1), %a1		/* a1 = next (node+0); node is plausible */
	subq.l #1, %d7
	bne.s  .Lwalk
.Lrestore:			/* refuse, or prune done: restore a0    */
	movea.l (%sp)+, %a0
.Lpass:
	jmp    GRAFT		/* run the stock change path unchanged  */
.Lfound:
	movea.l 0x8(%a1), %a1	/* a1 = entry = [current+8]            */
	move.l %a1, %d0		/* d0 = entry                          */
	cmpi.l #RAM_LO, %d0		/* entry a plausible in-RAM pointer?  */
	blt.s  .Lrestore
	cmpi.l #RAM_HI, %d0
	bge.s  .Lrestore
	move.l 0x2C(%a1), %d1	/* d1 = entry+0x2c owner              */
	move.l #PARENT, %d7	/* d7 = PARENT (walk counter is dead)  */
	cmp.l  %d7, %d1		/* owner == parent?                   */
	bne.s  .Lrestore
	moveb  #1, 0x30(%a1)	/* mark entry+0x30 := 1 (removable)    */
	move.l %a0, -(%sp)		/* push prune arg (parent)            */
	jsr    PRUNE		/* FUN_4011DA00(parent): takes the page */
	addq.l #4, %sp		/* lock itself, drops the stale entry, */
	bra.s  .Lrestore		/* rebuilds, releases it, preserves   */
				/* d2-d6/a2-fp; clobbers d0/d1/a0/a1  */
