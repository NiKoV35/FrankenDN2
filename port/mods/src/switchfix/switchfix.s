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
 * change branch performs zero list operations. The new machine's
 * parameter buffer is also never re-read: only the view-initialise/
 * reload call vtable[6](entry, parent, head) [vtable offset 0x18, the
 * trampoline FUN_4011C644 -> FUN_4005E9B6] re-reads it, and the stock
 * completion only ever fires it off a list mutation.
 *
 * Mechanism -- the 2-click variant (owner ruling 2027-01-01, after
 * trial v2 (4440545) proved the content fix on hardware but collapsed
 * stock's 2-YES flow to 1 click by pruning the menu view away): the
 * machine menu must STAY in the list after YES#1 -- stock's flow is
 * YES#1 commits (the menu stays), YES#2 dismisses it -- while the
 * parameter page's content loads. The two are separated by WAITING for
 * the menu to leave before reloading:
 *
 *   1. switchfix_hook (setter site 0x4004CC9A, jsr target 0x467F0000):
 *      on a sample->native switch (old>=5, new<5) snapshot the CURRENT
 *      entry -- the machine-menu view while the menu flow is up -- into
 *      switchfix_menu, set the pending flag, and tail-jump to the graft
 *      UNCHANGED. The graft runs the stock refresh+notify and jumps to
 *      SETTER_CONTINUE exactly as stock; the list is untouched, so the
 *      menu stays up and current (stock's 2-click flow preserved).
 *   2. switchfix_frame_hook (UI-loop presentation adapter FUN_4002E4EE,
 *      site 0x4002E4EE, jmp detour): every UI frame, if the pending flag
 *      is set, check whether the list's current entry is still the
 *      snapshotted one. While it is (the menu still up), keep waiting --
 *      the list is untouched, stock keeps drawing the menu. Once the
 *      menu has left (stock's YES#2 dismiss path, or any navigation that
 *      moves current), clear the flag and call vtable[6](entry, parent,
 *      head) on the NEW current entry -- the very reload call the stock
 *      MUT/add completion fires -- so the parameter page's buffer is
 *      re-read BEFORE the frame draws (the hook runs at the adapter's
 *      entry, ahead of the presenter).
 *
 * The fire context is trial v2's proven one: the adapter's frame context,
 * the list lock NOT held (the dismiss path's own rebuild has returned),
 * current = the parameter view, direct vtable[6] call. The vtable[6]
 * chain takes the list lock 5x (the MUT path FUN_4011D71E); fired
 * MID-mutation (trial v2: right after our own prune, in the same hook
 * invocation) that re-entrancy hangs the UI task in the emulator
 * (probe_hang_where ring: FRAMEHOOK->VT6->VT5->MUT#1..#5 -> silence).
 * This variant fires on a LATER frame, in a quiescent context (stock's
 * dismiss completion has fully returned), and the chain completes: the
 * emulator A/B (probe_second_yes, ~/IA/build/v16-trial3) verifies BOTH
 * halves -- after YES#1 the menu stays current (n=8, stock-identical;
 * the 2-click flow preserved), and after YES#2 the drawn frame is
 * BYTE-IDENTICAL to the round-trip recovery reference (stock control:
 * the 524 B blank signature) = the content loaded, with the UI alive
 * after the fire. The owner hardware-confirmed the 2-click flow and the
 * parameter load on the unit 2027-01-01 (trial 3).
 *
 * Known limits (ruled, not oversights):
 *   - A sample->native switch with NO menu flow snapshots whatever is
 *      current at the switch and therefore never fires (current ==
 *      snapshot until the list mutates): stock behaviour, the round
 *      trip reloads. (Trial v2's prune in that case would have removed
 *      the current view itself -- this variant is strictly safer there.)
 *   - The flag has no timeout: if the menu never leaves, nothing fires
 *      (harmless); a later unrelated list mutation can fire a redundant
 *      vtable[6] reload on whatever is current -- the same call the
 *      stock completion fires routinely, no corruption path found.
 *   - If the heap recycles the menu entry's address into a later view
 *      that becomes current, the wait never ends (stock behaviour).
 *   - A second s2n switch re-arms with a fresh snapshot (the old one is
 *      overwritten); a non-s2n switch does not disarm (the armed flag's
 *      next fire is a harmless redundant reload at worst).
 *
 * Pending-flag storage: two words in the chunk's .data (the sysmeter's
 * proven pattern -- zero-filled .data the copier restores every boot):
 * switchfix_pending (the arm) and switchfix_menu (the snapshot). The
 * blob is code + zero-filled .data; the copier copies the whole blob, so
 * both are zero at power-on. No .bss (the chunk loader does not zero it).
 *
 * Register contract -- setter hook (sampler_machine_persist.S header --
 * authoritative): the setter saves d2-d6/a2-a4 in its prologue and treats
 * d0/d1/d7/a0/a1 as scratch across the 0x4004CC9A call. This hook
 * clobbers only d0/a1 and preserves d2-d6/a2-a4. a0 (the Sound) is read
 * by the graft at entry; this hook never touches a0. On every path the
 * stack is balanced and the graft is entered with sp -> [0x4004CCA0],
 * exactly as the stock jsr at 0x4004CC9A leaves it; the graft consumes
 * that address and jmps 0x4004CCBA (it never returns through the
 * change-path body).
 *
 * Register contract -- frame hook (FUN_4002E4EE entry): the adapter's
 * first two instructions are movea.l (0x4,SP),A0 + movea.l (A0),A0
 * (6 bytes, exactly a jmp's width). The site edit is a JMP to the
 * trampoline (not a jsr), so the stack is exactly the adapter's stock
 * entry state at replay and (0x4,SP) reads args0; the trampoline replays
 * both and jumps back to 0x4002E4F4. At entry a0/d0/d1/a1 are scratch (the
 * adapter reloads a0 itself); a2, a3 and d7 are values the UI loop
 * carries across the adapter -- the wait path clobbers none of them
 * (it uses only the scratch d0/d1/a0/a1), and the fire path saves/restores
 * all three (the vtable[6] chain's stock functions do not reliably
 * preserve the callee-saved registers: the prune treats a2/d7 as
 * scratch, probe-proven). The hook clobbers nothing else.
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
 *   (= parent), entry+0x30 stale/removable byte. The completion's
 *   rebuild (FUN_4011D63A) picks current as the LAST node whose
 *   vtable[9](entry) [offset 0x24] is non-zero -- after the menu node
 *   leaves, that is the parameter page's view (trial v2 hardware-
 *   confirmed: vtable[6] on it loaded the new machine's parameters).
 *
 * Assembly notes (binutils 2.43.1, -mcpu=5475): cmpi.l #imm,(mem) is
 * rejected, so comparisons go through registers; Dn-BASED operands are
 * rejected outright in this ColdFire config ("invalid operand mode ...
 * needs 68020 or higher", even a bare (Dn)) -- every memory operand
 * here is An-based or absolute; and `$NN` is NOT a hex prefix in this
 * AT&T config (it evaluates to 0) -- all displacements/immediates use
 * 0xNN or decimal. Every constant below is verified by the builder's
 * dual-decoder round-trip.
 */

/* Provenance: addresses verified in Ghidra against the 1.11 section
 * (57b06a79...) and re-verified live in the ColdFire emulator on the
 * r028/v14/v15/v16 twins. Parent-anchor stability across the twins:
 * ~/IA/build/v16-debug/probe_parent.py, 2026-12-31. Mechanism history:
 * prune-at-graft (572ff60, trial v1 f678e3ed -- list fixed, content
 * still needed a round trip) -> vtable-reload injection (4440545, trial
 * v2 961c2d29 -- content fixed on hardware, but the prune collapsed
 * stock's 2-YES flow to 1 click) -> this 2-click variant (owner ruling
 * 2027-01-01: separate the content load from the menu dismissal -- the
 * menu stays until YES#2, the reload waits for it to leave),
 * HARDWARE-CONFIRMED 2027-01-01 (trial 3, 232 B blob bd6cde37...). */
	.equ PARENT,   0x44670630	/* page-view list parent singleton    */
	.equ SENTINEL, PARENT + 0x14	/* list sentinel = head field's address */
	.equ CUR_NODE, PARENT + 0x1C	/* current-node field (absolute read) */
	.equ GRAFT,    0x47ACFD68	/* R028 sampler_machine_persist     */
					/*   setter hook (runtime region)    */
	.equ FRAME_RET, 0x4002E4F4	/* FUN_4002E4EE + 6 (after the detour) */
	.equ RAM_LO,   0x44000000	/* plausible in-RAM pointer range   */
	.equ RAM_HI,   0x48000000

/* The arm + the snapshot: two words in .data, zero at boot
 * (copier-restored). switchfix_pending is set by the setter hook on an
 * s2n switch; switchfix_menu holds the entry that was current at the
 * switch (the machine-menu view while the menu flow is up) -- the frame
 * hook waits until current is no longer that entry. */
	.data
	.align 4
switchfix_pending:
	.long 0
switchfix_menu:
	.long 0

	.text
/* --- setter hook (site 0x4004CC9A -> jsr this) ---
 * d2 = new Machine type, d6 = old type (the setter's change-branch
 * registers). On s2n: snapshot the current entry (the machine-menu view
 * while the menu flow is up) into switchfix_menu, set the pending flag,
 * tail-jump to the graft. On every other path: tail-jump to the graft
 * with nothing touched. d0/a1 are scratch per the setter's register
 * contract; a0 (the Sound) is read by the graft at entry and is never
 * touched here. An implausible current node/entry (empty list, anchor
 * drift) does not arm -- stock behaviour, the round trip reloads. */
switchfix_hook:
	cmpi.l #5, %d2		/* new >= 5 (a sample Machine)?        */
	bge.s .Lpass		/*   yes -> not sample->native, pass   */
	cmpi.l #5, %d6		/* old >= 5 (was a sample)?            */
	blt.s .Lpass		/*   no  -> not sample->native, pass   */
	move.l   CUR_NODE, %d0	/* d0 = current node (absolute read)   */
	cmpi.l   #SENTINEL, %d0	/* empty/abnormal list -> do not arm   */
	beq.s   .Lpass
	cmpi.l   #RAM_LO, %d0	/* node a plausible in-RAM pointer?   */
	blt.s   .Lpass
	cmpi.l   #RAM_HI, %d0
	bge.s   .Lpass
	move.l   %d0, %a1		/* a1 = node (An base; a1 is scratch)  */
	move.l   0x8(%a1), %d0	/* d0 = entry = [current+8]            */
	cmpi.l   #RAM_LO, %d0	/* entry a plausible in-RAM pointer?  */
	blt.s   .Lpass
	cmpi.l   #RAM_HI, %d0
	bge.s   .Lpass
	move.l   %d0, switchfix_menu	/* park the wait target          */
	moveq    #1, %d0		/* arm the deferred reload            */
	move.l   %d0, switchfix_pending
.Lpass:
	jmp    GRAFT		/* run the stock change path unchanged  */

/* --- frame hook (site 0x4002E4EE -> jsr this; trampoline below) ---
 * Every UI frame. If the pending flag is set: is the list's current
 * entry still the snapshotted one (the machine menu while the menu flow
 * is up)? While yes, keep waiting -- the list is untouched, stock keeps
 * drawing the menu (the 2-click flow). Once the menu has left (stock's
 * YES#2 dismiss path or any navigation), clear the flag (belt-and-braces
 * re-entrancy guard -- the completion's own rebuild calls the presenter
 * directly, never through this adapter) and reload the NEW current entry
 * with vtable[6](entry, parent, head) -- the view-initialise/reload call
 * the stock MUT/add completion fires -- so the parameter page's buffer
 * is re-read before this frame draws (the hook runs at the adapter's
 * entry, ahead of the presenter). A2, A3 and D7 are saved/restored
 * across the fire path: the UI loop carries them across the adapter and
 * the vtable[6] chain's stock functions do not reliably preserve them. */
switchfix_frame_hook:
	move.l   switchfix_pending, %d0	/* d0 = pending flag           */
	beq.s    .Lframe_done	/* clear -> nothing to do               */
	lea      PARENT, %a0		/* a0 = parent                      */
	move.l   0x1C(%a0), %d1		/* d1 = current node (parent+0x1c)  */
	cmpi.l   #SENTINEL, %d1		/* empty/abnormal list -> wait      */
	beq.s    .Lframe_done
	cmpi.l   #RAM_LO, %d1		/* node a plausible in-RAM pointer? */
	blt.s    .Lframe_done
	cmpi.l   #RAM_HI, %d1
	bge.s    .Lframe_done
	move.l   %d1, %a1		/* a1 = node (An base; a1 is        */
				/*   scratch at the adapter entry)   */
	move.l   0x8(%a1), %d1		/* d1 = current entry = [node+8]    */
	cmpi.l   #RAM_LO, %d1		/* entry plausible in-RAM pointer?  */
	blt.s    .Lframe_done
	cmpi.l   #RAM_HI, %d1
	bge.s    .Lframe_done
	cmp.l    switchfix_menu, %d1	/* still the wait target (the menu*/
	beq.s    .Lframe_done	/* still up)? -> keep waiting          */
	/* --- the menu has left: reload the new current view --- */
	clr.l    switchfix_pending	/* clear BEFORE the completion      */
	move.l   %a2, -(%sp)		/* save A2                          */
	move.l   %a3, -(%sp)		/* save A3                          */
	move.l   %d7, -(%sp)		/* save D7                          */
	move.l   0x14(%a0), %d0		/* d0 = head = [parent+0x14]        */
	move.l   %d1, %a1		/* a1 = entry (An base)             */
	movea.l  (%a1), %a2		/* a2 = vtable = [entry]            */
	movea.l  0x18(%a2), %a3		/* a3 = vtable[6] (offset 0x18)     */
	/* Push args in reverse order: head, parent, entry (the calling
	 * convention verified at the stock MUT site 0x4011D850 and
	 * proven on hardware by trial v2). */
	move.l   %d0, -(%sp)		/* push head                        */
	move.l   %a0, -(%sp)		/* push parent                      */
	move.l   %a1, -(%sp)		/* push entry                       */
	jsr      (%a3)		/* vtable[6](entry, parent, head)    */
	lea      12(%sp), %sp		/* caller cleanup (3 args)           */
	move.l   (%sp)+, %d7		/* restore D7                        */
	move.l   (%sp)+, %a3		/* restore A3                        */
	move.l   (%sp)+, %a2		/* restore A2                        */
.Lframe_done:
	rts				/* back to the trampoline             */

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
 * path. */
	.globl switchfix_trampoline
switchfix_trampoline:
	jsr    switchfix_frame_hook	/* the deferred completion check   */
	movea.l 0x4(%sp), %a0	/* replay: movea.l (0x4,SP),A0       */
	movea.l (%a0), %a0	/* replay: movea.l (A0),A0            */
	jmp    FRAME_RET		/* back into FUN_4002E4EE+6          */
