	.text
	.global switchfix_hook
	.global switchfix_frame_hook
/* switchfix -- V1.6 sample->native Machine-switch display fix.
 *
 * Bug: switching a track from a sample-based Machine (ids 5..10) to a
 * native one (ids 0..3) leaves the UI page-view list (boot singleton
 * parent 0x44670630) with the seven real views CLOSED (+0x17=1) and the
 * stale machine-menu view OPEN + current (parent+0x1c), so the page keeps
 * drawing the now-closed real view -> blank parameters, chrome intact,
 * until a page round trip runs the stock prune. The Machine setter's
 * change branch performs zero list operations.
 *
 * Mechanism (revised 2027-01-01 after the Task-11 twin test showed the
 * shipped prune-at-graft-entry hook leaves the page PARTIAL): the stock
 * page completion is MUTATION-driven -- it fires off a list mutation
 * (the MUT/add path FUN_4011D71E). R028 (stock) at the menu exit fires
 * MUT -> REBUILD -> PRUNE -> REBUILD -> PRESENT and the frame completes;
 * pruning the stale view EARLY (at the graft entry, before the graft's
 * refresh+notify) leaves nothing to fire at the menu exit, and the prune's
 * own rebuild runs before refresh+notify has written the new machine's
 * view state, so the repaint reads stale content and does not stick.
 *
 * Fix: defer the completion past the graft.
 *   1. switchfix_hook (setter site 0x4004CC9A, jsr target 0x467F0000):
 *      on a sample->native switch (old>=5, new<5) set the pending flag
 *      and tail-jump to the graft UNCHANGED. The graft runs the stock
 *      refresh+notify and jumps to SETTER_CONTINUE exactly as stock.
 *   2. switchfix_frame_hook (UI-loop presentation adapter FUN_4002E4EE,
 *      site 0x4002E4EE, jmp detour): every UI frame, if the pending flag
 *      is set, clear it and run the mark+prune -- now AFTER the graft's
 *      refresh+notify, so the completion repaints from ready view state.
 *      The adapter tail-branches to the presenter PRESENT (0x4002E322);
 *      the completion's own rebuild calls PRESENT directly, never through
 *      the adapter, so the completion cannot re-enter the hook -- the
 *      flag is still cleared BEFORE the completion as a belt-and-braces
 *      guard. Site redirect 2027-01-01: the original candidate
 *      FUN_401250D0 (0x401250D0) is NEVER called in the UI flow
 *      (probe_sites: FRAME=0 across every phase; its only xref is a
 *      callback-table DATA entry in FUN_40125CBE).
 *
 * Pending-flag storage: one word in the chunk's .data (the sysmeter's
 * proven pattern -- a zero-filled .data block the copier restores every
 * boot). The blob is code + one zero-filled data word; the copier copies
 * the whole blob, so the flag is zero at power-on. No .bss (the chunk
 * loader does not zero it).
 *
 * Register contract -- setter hook (sampler_machine_persist.S header --
 * authoritative): the setter saves d2-d6/a2-a4 in its prologue and treats
 * d0/d1/d7/a0/a1 as scratch across the 0x4004CC9A call. This hook clobbers
 * only d0/a0 and preserves d2-d6/a2-a4. a0 (the Sound) is read by the
 * graft at entry; the setter hook only writes the flag and tail-jumps, so
 * a0 is untouched. On every path the stack is balanced and the graft is
 * entered with sp -> [0x4004CCA0], exactly as the stock jsr at
 * 0x4004CC9A leaves it; the graft consumes that address and jmps
 * 0x4004CCBA (it never returns through the change-path body).
 *
 * Register contract -- frame hook (FUN_4002E4EE entry): the adapter's
 * first two instructions are movea.l (0x4,SP),A0 + movea.l (A0),A0
 * (6 bytes, exactly a jmp's width). The site edit is a JMP to the
 * trampoline (not a jsr), so the stack is exactly the adapter's stock
 * entry state at replay and (0x4,SP) reads args0; the trampoline replays
 * both and jumps back to 0x4002E4F4. At entry a0/d0/d1/a1 are scratch (the
 * adapter reloads a0 itself); a2 and d7 are the UI loop's callee-saved
 * values -- the hook saves/restores a2 (the completion's prune treats it
 * scratch) and saves/restores d7 (the walk cap and the prune both
 * clobber it). The hook clobbers nothing else.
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
 * r028/v14/v15/v16 twins. Parent-anchor stability across the twins:
 * ~/IA/build/v16-debug/probe_parent.py, 2026-12-31. Completion-trigger
 * RE: probe_trace_completion.py + probe_trace_draw.py + probe_objid.py +
 * probe_trigger.py, 2026-12-31/2027-01-01. */
	.equ PARENT,   0x44670630	/* page-view list parent singleton    */
	.equ SENTINEL, PARENT + 0x14	/* list sentinel = head field's address */
	.equ PRUNE,    0x4011DA00	/* FUN_4011DA00(parent): drop +0x30   */
					/*   entries, rebuild, self-locking   */
	.equ GRAFT,    0x47ACFD68	/* R028 sampler_machine_persist     */
					/*   setter hook (runtime region)    */
	.equ FRAME_RET, 0x4002E4F4	/* FUN_4002E4EE + 6 (after the detour) */
	.equ RAM_LO,   0x44000000	/* plausible in-RAM pointer range   */
	.equ RAM_HI,   0x48000000
	.equ MAXNODES, 16		/* walk cap (design section The fix) */

/* The pending flag: one word in .data, zero at boot (copier-restored).
 * Set by the setter hook on an s2n switch; cleared by the frame hook
 * before it runs the completion. */
	.data
	.align 4
switchfix_pending:
	.long 0

	.text
/* --- setter hook (site 0x4004CC9A -> jsr this) ---
 * d2 = new Machine type, d6 = old type (the setter's change-branch
 * registers). On s2n: set the pending flag, tail-jump to the graft.
 * On every other path: tail-jump to the graft with nothing touched. */
switchfix_hook:
	cmpi.l #5, %d2		/* new >= 5 (a sample Machine)?        */
	bge.s .Lpass		/*   yes -> not sample->native, pass   */
	cmpi.l #5, %d6		/* old >= 5 (was a sample)?            */
	blt.s .Lpass		/*   no  -> not sample->native, pass   */
	moveq #1, %d0		/* arm the deferred completion          */
	move.l %d0, switchfix_pending
.Lpass:
	jmp    GRAFT		/* run the stock change path unchanged  */

/* --- frame hook (site 0x4002E4EE -> jsr this; trampoline below) ---
 * Every UI frame. If the pending flag is set: clear it (belt-and-braces
 * re-entrancy guard -- the completion's rebuild calls the presenter
 * directly, never through this adapter), then run the mark+prune on the
 * page-view list. A2 and D7 are the UI loop's callee-saved values and
 * the completion's prune treats both as scratch, so save/restore them
 * across the completion. */
switchfix_frame_hook:
	move.l switchfix_pending, %d0	/* d0 = pending flag            */
	beq.s    .Lframe_done	/* clear -> nothing to do            */
	clr.l    switchfix_pending	/* clear BEFORE the completion   */
	move.l   %a2, -(%sp)		/* save A2 (prune treats it scratch) */
	move.l   %d7, -(%sp)		/* save D7 (walk cap + prune clobber) */
	/* --- mark the stale current entry removable + prune --- */
	lea    PARENT, %a0		/* a0 = parent                       */
	move.l 0x1C(%a0), %d0	/* d0 = current node (parent+0x1c)     */
	movea.l 0x14(%a0), %a1	/* a1 = head (parent+0x14), walk cursor */
	moveq  #MAXNODES, %d7	/* walk cap                             */
.Lfwalk:
	move.l %a1, %d1		/* d1 = node                           */
	cmpi.l #RAM_LO, %d1		/* node a plausible in-RAM pointer?   */
	blt.s  .Lfdone		/*   no  -> refuse: anchor not as proved */
	cmpi.l #RAM_HI, %d1
	bge.s  .Lfdone
	cmp.l  %d0, %d1		/* node == current?                   */
	beq.s  .Lffound
	cmpi.l #SENTINEL, %d1	/* node == sentinel -> current not in list */
	beq.s  .Lfdone
	movea.l (%a1), %a1		/* a1 = next (node+0); node is plausible */
	subq.l #1, %d7
	bne.s  .Lfwalk
.Lfdone:
	move.l   (%sp)+, %d7		/* restore D7                         */
	move.l   (%sp)+, %a2		/* restore A2                         */
.Lframe_done:
	rts				/* back to the trampoline              */
.Lffound:
	movea.l 0x8(%a1), %a1	/* a1 = entry = [current+8]            */
	move.l  %a1, %d0		/* d0 = entry                          */
	cmpi.l #RAM_LO, %d0		/* entry a plausible in-RAM pointer?  */
	blt.s   .Lfdone
	cmpi.l #RAM_HI, %d0
	bge.s   .Lfdone
	move.l 0x2C(%a1), %d1	/* d1 = entry+0x2c owner              */
	move.l  #PARENT, %d7	/* d7 = PARENT (walk counter is dead)  */
	cmp.l   %d7, %d1		/* owner == parent?                   */
	bne.s   .Lfdone
	moveb  #1, 0x30(%a1)	/* mark entry+0x30 := 1 (removable)    */
	move.l  %a0, -(%sp)		/* push prune arg (parent)            */
	jsr    PRUNE		/* FUN_4011DA00(parent): takes the page */
	addq.l #4, %sp		/* lock itself, drops the stale entry, */
	/* rebuilds, releases it */
	/* NOW: reload the new current view and call vtable[6] to re-read its params */
	move.l  #PARENT, %a0	/* A0 = parent (0x44670630) */
	movea.l 0x1c(%a0), %a1	/* A1 = current node = parent+0x1c */
	movea.l 0x8(%a1), %a1	/* A1 = entry = [current+8] */
	/* Load head (sentinel) from parent+0x14 */
	move.l  0x14(%a0), %d0	/* D0 = head = parent+0x14 */
	/* Load the vtable pointer from the entry */
	movea.l (%a1), %a2	/* A2 = vtable = [entry] */
	/* Load the function pointer from vtable[6] (offset 0x18) */
	movea.l 0x18(%a2), %a3	/* A3 = vtable[6] function pointer */
	/* Push args in reverse order: head, parent, entry */
	move.l  %d0, -(%sp)	/* push head */
	move.l  %a0, -(%sp)	/* push parent */
	move.l  %a1, -(%sp)	/* push entry */
	/* Call vtable[6](entry, parent, head) */
	jsr    (%a3)
	/* Clean up the stack */
	lea     12(%sp), %sp
	bra.s   .Lfdone

/* --- trampoline at 0x4002E4EE (the site's first 6 bytes) ---
 * The site's original first two instructions, replayed after the hook:
 *   206f0004    movea.l (0x4,SP),A0
 *   2050        movea.l (A0),A0
 * then jump back to 0x4002E4F4. The site edit (0x4002E4EE) is a JMP to
 * this trampoline, NOT a jsr: a jmp leaves the stack exactly as the
 * adapter's stock entry left it (SP -> [caller_ret][args0]), so the
 * replay's (0x4,SP) reads args0 -- the adapter's argument slot -- exactly
 * as stock, with the deferred completion already run. (A jsr would push
 * this trampoline's return address, shifting the stack by 4; the replay
 * would then read that address as args0, dereference it as a pointer and
 * fault -- the 2027-01-01 boot-hang root cause.) The trampoline ends in
 * `jmp FRAME_RET`, never rts, so it needs no return address. The hook
 * (switchfix_frame_hook) runs BEFORE these and is stack-balanced on every
 * path. (Same 18 bytes as the FUN_401250D0 trampoline it replaces -- that
 * site was dead, never entered.) */
	.globl switchfix_trampoline
switchfix_trampoline:
	jsr    switchfix_frame_hook	/* the deferred completion check   */
	movea.l 0x4(%sp), %a0	/* replay: movea.l (0x4,SP),A0       */
	movea.l (%a0), %a0	/* replay: movea.l (A0),A0            */
	jmp    FRAME_RET		/* back into FUN_4002E4EE+6          */
