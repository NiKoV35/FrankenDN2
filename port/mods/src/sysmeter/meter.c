/* sysmeter -- the V1.3 system meter for the Digitone II OS 1.11 (frankendn2).
 *
 * A port of dn2-wishes' system meter (csrc/meter/meter.c, OS 1.12) in the
 * CPU+RAM scope the owner set (2026-12-28): no DSP row, no NOTE/CUT/FX bottom
 * line, no load labels. The dn2-wishes meter is derived from irpina/digihealth
 * (sysinfo.s) through dn2mk2's usbprobe (csrc/usbprobe/timing.S),
 * GPL-2.0-or-later, used here under GPL-3.0-or-later within this
 * AGPL-3.0-or-later project. Every stock address is 1.11's and was byte-checked
 * against the stage's actual parent -- the R028 expanded projection (the
 * a91fcb8d… reviewed output, == the gate build) -- before the spec was written
 * (2026-12-29; the anchors live in port/mods/specs_v13/sysmeter.json).
 *
 * While up, a box over the page body reads two rows:
 *
 *     CPU  42  ########|
 *     RAM   9  ##
 *
 * - CPU: the ColdFire's load in percent over the last half second:
 *   1 - (idle - ISR-in-idle) / elapsed. The numbers come from the R-chain
 *   baseline's own accounting: the R028 parent already carries dn2-wishes'
 *   algorithm re-anchored to 1.11 (the context switch credits the idle task's
 *   parked time, the ISR exit its time, both in DMA-timer ticks), so the meter
 *   reads those counters instead of installing hooks of its own -- the spec's
 *   guards pin the three baseline sites, so a parent without them refuses.
 *   Two known biases, documented for the owner: the ISR correction is "ISR
 *   time while the idle task is current" rather than dn2-wishes' interval-gated
 *   isr_in_idle; and the baseline credits no time to the prio-2 file worker
 *   (dn2-wishes does), so LOAD/SAVE time reads as load. Under the emulator
 *   DTCN0 reads 0 and the figure stays --; the numbers are a hardware-trial
 *   item.
 * - RAM: the main buddy heap's used share in percent: 1 - free / total, the free
 *   part walked under the heap's own lock as digihealth walks it (a block counted
 *   only when aligned to its order and its last word is its size, a link followed
 *   only through an intact header; fault-tolerant -- RAM above the BSS may be
 *   garbage).
 *
 * The owner's hotkey (2026-12-28), replacing dn2-wishes' TEMPO gestures: a long
 * press (2 s, 3000 frames at 1500 Hz) on VOICE opens the meter; NO closes it; a
 * page key's press closes it and goes on to stock (its page opens as usual);
 * PLAY and STOP pass; every other key and knob item is dropped while it is up, a
 * dropped key's repeats and release going with it, whenever they come. Off after
 * every power-on.
 *
 * Draw path -- the v0.22 canvas route, hardware-proven on 1.11: mtr_poll (the
 * UI loop's redraw test) marks the screen dirty; stock redraws the page into the
 * canvas it hands the screen draw; mtr_draw (after stock's screen) paints the
 * box whole onto that canvas. No FB_BACK/GLASS and no partial updates (a
 * 1.12-only optimisation): the whole box is redrawn every REDRAW frames while it
 * is up.
 *
 * State: one 256-byte block (mtr_state) in the chunk's own .data -- the copier
 * restores its zeros at every boot, so the meter is off after every power-on and
 * the MTR1 magic check in mtr_poll is belt-and-braces. Never .bss: the chunk
 * loader does not zero it.
 *
 * Everything here runs in the UI task's context (the three C hooks hang off the
 * UI loop). The baseline's counters are read across their writer as single
 * 32-bit words -- the same discipline dn2-wishes' hooks used at their boundary.
 */

typedef unsigned int u32;
typedef unsigned char u8;

#define SET_DIRTY ((void (*)(void *))0x4011D2FEu)
/* The POLL site's stock target (the site's current jsr): the baseline's
 * redraw-request wrapper -- frame-recorder path, ending in stock's IS_DIRTY,
 * a superset of its contract. The spec's edit pins the site to this target;
 * the poll hook chains through it. */
#define POLL_TARGET ((u8 (*)(void *))0x47A53F2Cu)
#define SCREEN_DRAW ((u32 (*)(void *, void *))0x4011D32Au)
#define UI_POP    ((u32 (*)(void *))0x40001928u)    /* the UI queue's receive */
#define CANVAS_BUF(cv) (*(u8 **)((u8 *)(cv) + 16))  /* the canvas ctor: +16 the buffer */
#define FRAMES (*(volatile u32 *)0x4058E8D4u)       /* audio frames since boot, 1,500 a second */
#define DTCN0 (*(volatile u32 *)0xFC07000Cu)        /* DMA timer 0's counter */
#define HEAP_CB ((volatile u32 *)0x4029EB9Cu)       /* the main buddy heap's descriptor */
#define HEAP_MTX ((void *)0x445E1E40u)
/* The R-chain baseline's own CPU accounting, in DMA-timer ticks: the R028
 * parent carries dn2-wishes' algorithm re-anchored to 1.11, and the spec's
 * guards pin its three sites (switch @0x40000438, ISR-entry stamp @0x40025E3E,
 * ISR exit @0x40027B82), so a parent without them refuses. BL_ISR_IN_IDLE is
 * the ISR's time while the idle task is current -- dn2-wishes' isr_in_idle,
 * approximated by CUR_TCB==IDLE at ISR exit instead of by the interval flag. */
#define BL_IDLE        (*(volatile u32 *)0x402CF8A4u)  /* the idle task's parked time */
#define BL_ISR_IN_IDLE (*(volatile u32 *)0x402CF8A0u)  /* ISR time while idle is current */
#define BL_SWITCHES    (*(volatile u32 *)0x402CF8A8u)  /* context switches */
#define LOCK   ((void (*)(void *))0x40001608u)
#define UNLOCK ((void (*)(void *))0x4000172Au)

#define WINDOW 750u                     /* frames: half a second */
#define REDRAW 375u                     /* frames: the meter updated 4 times a second while up */
#define LIST_BOUND 4096                 /* one free list's walk, at most (digihealth's) */
#define HOLD_FRAMES 3000u               /* frames: 2 s on VOICE opens the meter (the owner's hotkey) */
#define PEAK_HOLD 4500u                 /* frames: a peak tick stays 3 s */

/* The meter's state: its own 256-byte block in the chunk's .data (the copier
 * restores the zeros at every boot; the MTR1 check below is belt-and-braces).
 * The CPU figure reads the baseline's counters (BL_* above), not these words. */
#define MTR ((volatile u32 *)mtr_state)
enum {
    MTR_MAGIC_W, MTR_CPU, MTR_HEAP, MTR_HEAP_OK, MTR_HEAP_FAULTS, MTR_DRAWS,              /* the figures */
    MTR_W_AT, MTR_W_T, MTR_W_IDLE, MTR_W_ISR, MTR_W_SW, MTR_HEAP_AT, MTR_DRAW_NEXT, MTR_BIG_WAS,
    MTR_HEAP_TOT, MTR_CPK, MTR_CPK_AT,                                                    /* the bars */
    MTR_WORDS
};
_Static_assert(MTR_WORDS * 4 <= 256, "the meter's block");
#define MTR_MAGIC 0x4D545231u           /* 'MTR1' */

u32 mtr_state[64] __attribute__((section(".data"))) = {0};

#define LD_ __attribute__((section(".data")))
int mtr_on LD_ = 0;                     /* the meter is up (opened by the VOICE hold; NO / a page key closes) */
u32 eat_lo LD_ = 0, eat_hi LD_ = 0;     /* keys (codes 0..63) whose press the meter took */
u32 mtr_voice_at LD_ = 0;               /* FRAMES at the current VOICE press (the hold's clock) */
int mtr_voice_down LD_ = 0;             /* VOICE pressed, the hold's tracking running */
u32 mtr_opens LD_ = 0;                  /* (the checks) the meter opened by the hold */
u32 mtr_no_offs LD_ = 0, mtr_page_offs LD_ = 0;   /* (the checks) closed by NO / by a page key */
u32 mtr_dropped LD_ = 0;                /* (the checks) items dropped while up */

#define mtr_cpu (*(volatile int *)&MTR[MTR_CPU])
#define mtr_heap MTR[MTR_HEAP]
#define mtr_heap_ok MTR[MTR_HEAP_OK]
#define mtr_heap_faults MTR[MTR_HEAP_FAULTS]
#define mtr_draws MTR[MTR_DRAWS]
#define w_at MTR[MTR_W_AT]
#define w_t MTR[MTR_W_T]
#define w_idle MTR[MTR_W_IDLE]
#define w_isr MTR[MTR_W_ISR]
#define w_sw MTR[MTR_W_SW]
#define heap_at MTR[MTR_HEAP_AT]
#define draw_next MTR[MTR_DRAW_NEXT]
#define big_was MTR[MTR_BIG_WAS]        /* the meter up at the last poll */
#define mtr_heap_tot MTR[MTR_HEAP_TOT]
#define cpk (*(volatile int *)&MTR[MTR_CPK])
#define cpk_at MTR[MTR_CPK_AT]

/* The ColdFire's load, percent, over the last half second: the baseline's
 * idle-interval ticks less the ISR's time inside them, against the DMA clock's
 * elapsed ticks (the baseline's own accumulation -- see BL_* above). Under the
 * emulator DTCN0 reads 0, so the figure stays -- there; the numbers are a
 * hardware-trial item. */
static void cpu_window(void)
{
    u32 now = DTCN0, idle = BL_IDLE, isr = BL_ISR_IN_IDLE, sw = BL_SWITCHES;
    u32 dt = now - w_t, di = idle - w_idle, dr = isr - w_isr;
    if (w_at && sw != w_sw && dt >= 1000u) {   /* the scheduler ran and the clock moved */
        u32 parked = di > dr ? di - dr : 0u;
        u32 pm = parked / (dt / 1000u);
        mtr_cpu = pm >= 1000u ? 0 : (int)(1000u - pm);
    }
    w_t = now, w_idle = idle, w_isr = isr, w_sw = sw;
}

/* The main heap's free share, walked under its own lock as digihealth walks it;
 * fault-tolerant (a failed check cuts that list's walk short and counts). */
static void heap_walk(void)
{
    const u8 *base = (const u8 *)HEAP_CB[1];
    const int *heads = (const int *)HEAP_CB[3];
    int top = (int)HEAP_CB[4];
    if (!base || !heads || top < 0)
        return;                                 /* the heap not set up yet */
    LOCK(HEAP_MTX);
    u32 units = 0, faults = 0;
    if (top > 31)
        top = 31;
    for (int order = 0; order <= top; order++) {
        int b = heads[order];
        u32 size = 1u << order;
        for (int n = LIST_BOUND; b >= 0 && n > 0; n--) {
            const u32 *h = (const u32 *)(base + ((u32)b << 4));
            if (((u32)b & (size - 1u))
                    || *(const u32 *)(base + (((u32)b + size) << 4) - 4) != size
                    || h[0] != ~(h[1] + h[2])) {
                faults++;                       /* a walk cut short by a failed check */
                break;
            }
            units += size;
            b = (int)h[2];
        }
    }
    UNLOCK(HEAP_MTX);
    mtr_heap = units << 4;
    mtr_heap_tot = HEAP_CB[5] << 4;             /* the heap's size, its units at +0x14 */
    mtr_heap_faults += faults;
    mtr_heap_ok = 1;
}

static int pct_of_pm(int pm)                    /* permille -> percent, -1 kept */
{
    return pm < 0 ? -1 : (pm + 5) / 10;
}

/* a peak held PEAK_HOLD frames, then following the figure down; -1 (no figure)
 * once it has aged out */
static void peak(volatile u32 *pk, volatile u32 *at, int v, u32 f)
{
    if ((v >= 0 && v >= (int)*pk) || f - *at > PEAK_HOLD) {
        *pk = (u32)v;
        *at = f;
    }
}

static int heap_pct(void)               /* the main heap's used share, -1 not walked yet */
{
    if (!mtr_heap_ok || mtr_heap_tot < mtr_heap || mtr_heap_tot < 100u)
        return -1;
    u32 used = mtr_heap_tot - mtr_heap, pc = used / (mtr_heap_tot / 100u);
    return pc > 100u ? 100 : (int)pc;
}

#define K_VOICE  50u               /* the VOICE switch: the meter's hotkey, and a page key */
#define K_NO      12u
#define K_PLAY    20u
#define K_STOP    21u
#define F_PRESS   0x01u
#define F_REPEAT  0x08u
#define F_RELEASE 0x10u

/* the keys that open a page or a menu of their own: TRIG, SRC, FLTR, AMP, FX, MOD,
 * PRESET, SETTINGS (codes 1..8), LEVEL, VOICE, ARP (49..51) */
static int page_key(u32 code)
{
    return (code >= 1u && code <= 8u) || (code >= 49u && code <= 51u);
}

/* the keys that keep working with the meter up */
static int passes(u32 code)
{
    return code == K_PLAY || code == K_STOP || page_key(code);
}

/* Every UI item, first (the hook at the queue's receive): read, never changed;
 * -> 1 when the item is the meter's (the hook drops it: IT_DROP over its type,
 * which stock's dispatch loop skips). The owner's hotkey: a long press (2 s) on
 * VOICE opens the meter (mtr_poll's hold check -- the press itself goes to stock
 * at once, a tap cannot be delayed); while it is up, NO's press turns it off, a
 * page key's press turns it off and goes on to stock, PLAY and STOP pass, and
 * every other key and knob item is dropped -- a dropped key's repeats and its
 * release go with it, whenever they come. */
int mtr_key(const u8 *it)
{
    if (it[0] > 1u)                             /* keys (0) and knobs (1) only */
        return 0;
    u32 code = (u32)it[4] << 24 | (u32)it[5] << 16 | (u32)it[6] << 8 | it[7];
    u32 fl = it[11];
    int down = (fl & F_PRESS) && !(fl & F_RELEASE), fresh = down && !(fl & F_REPEAT);
    if (it[0] == 0 && code < 64u) {
        u32 *w = code < 32u ? &eat_lo : &eat_hi, b = 1u << (code & 31u);
        if (*w & b) {
            if (!fresh) {                       /* a key the meter took: its repeat, or its release (the last) */
                if (!down)
                    *w &= ~b;
                mtr_dropped++;
                return 1;
            }
            *w &= ~b;                           /* (a new press: its release went elsewhere) */
        }
    }
    if (it[0] == 0 && code == K_VOICE) {        /* the hotkey: track the press for the hold */
        if (down) {
            if (fresh) {
                mtr_voice_at = FRAMES;
                mtr_voice_down = 1;
            }
        } else {
            mtr_voice_down = 0;                 /* let go: a tap (or a hold already completed --
                                                 * mtr_poll cleared the tracking when it opened) */
        }
    }
    if (it[0] == 0 && !down)
        return 0;                               /* another key let go: nothing (it went down before) */
    int up = mtr_on;
    if (it[0] == 0 && mtr_on && fresh && page_key(code)) {
        mtr_on = 0;                             /* a page key: the meter off (mtr_poll's full redraw brings the page) */
        mtr_page_offs++;
    }
    if (!up || (it[0] == 0 && passes(code)))
        return 0;
    if (it[0] == 0 && code == K_NO && fresh && mtr_on) {
        mtr_on = 0;                             /* NO: the meter off, the page as it was */
        mtr_no_offs++;
    }
    if (it[0] == 0 && code < 64u)
        *(code < 32u ? &eat_lo : &eat_hi) |= 1u << (code & 31u);
    mtr_dropped++;
    return 1;
}

#define FIG_END 53                      /* the figure, right-aligned, ends before this column
                                         * (3 digits from x 29, past RAM, the widest word, x 1..27) */
#define BAR_X0  53
#define BAR_W   74
/* Two rows of 16 px under the title bar (glass rows, 0 the bottom: CPU 38..53,
 * RAM 22..37; the DSP row dn2-wishes has at 38..53 and the page under it stay
 * stock's -- the owner's CPU+RAM scope, 2026-12-28). A band is drawn into IMG,
 * 3 bytes a column (the band's pages from its lowest), and put into the frame
 * within its own rows only. */
#define NBANDS  2
static const u8 BAND_Y0[NBANDS] = {38, 22};
static const u8 BAND_H[NBANDS] = {16, 16};

static void bpx(u8 *img, int band, int x, int t)   /* a band's pixel: x 0..127, t from its top */
{
    int y = BAND_Y0[band] + BAND_H[band] - 1 - t;
    img[3 * x + (y >> 3) - (BAND_Y0[band] >> 3)] |= (u8)(0x80u >> (y & 7));
}

static void big_glyph(u8 *img, int band, int x, int t, const u8 *g, int w)   /* a W-wide glyph at twice its size */
{
    for (int r = 0; r < 5; r++)
        for (int c = 0; c < w; c++)
            if (g[r] >> (w - 1 - c) & 1u)
                for (int d = 0; d < 4; d++)
                    bpx(img, band, x + 2 * c + (d & 1), t + 2 * r + (d >> 1));
}

/* 3 x 5 glyphs, rows top to bottom, bit 2 the left column (dn2-wishes' table,
 * ported whole -- no renumbering) */
static const u8 GLYPH[][5] = {
    {7, 5, 5, 5, 7}, {2, 6, 2, 2, 7}, {7, 1, 7, 4, 7}, {7, 1, 3, 1, 7}, {5, 5, 7, 1, 1},
    {7, 4, 7, 1, 7}, {7, 4, 7, 5, 7}, {7, 1, 1, 2, 2}, {7, 5, 7, 5, 7}, {7, 5, 7, 1, 7},
    {6, 5, 5, 5, 6},    /* 10 D */
    {7, 4, 4, 4, 7},    /* 11 C */
    {5, 5, 7, 5, 5},    /* 12 H */
    {5, 5, 6, 5, 5},    /* 13 K */
    {5, 7, 7, 5, 5},    /* 14 M */
    {0, 0, 7, 0, 0},    /* 15 - */
    {0, 0, 0, 0, 2},    /* 16 . */
    {0, 0, 0, 0, 0},    /* 17 space */
    {6, 5, 6, 4, 4},    /* 18 P */
    {7, 4, 7, 1, 7},    /* 19 S */
    {5, 5, 5, 5, 7},    /* 20 U */
    {6, 5, 6, 5, 5},    /* 21 R */
    {2, 5, 7, 5, 5},    /* 22 A */
    {1, 1, 1, 0, 1},    /* 23 ! (1 wide) */
    {4, 4, 4, 4, 7},    /* 24 L */
    {7, 2, 2, 2, 7},    /* 25 I */
    {6, 5, 5, 5, 5},    /* 26 N */
    {7, 2, 2, 2, 2},    /* 27 T */
    {7, 4, 6, 4, 7},    /* 28 E */
    {7, 4, 6, 4, 4},    /* 29 F */
    {5, 5, 2, 5, 5},    /* 30 X */
};

static int gi(char ch)
{
    if (ch >= '0' && ch <= '9')
        return ch - '0';
    switch (ch) {
    case 'D': return 10;
    case 'C': return 11;
    case 'H': return 12;
    case 'K': return 13;
    case 'M': return 14;
    case '-': return 15;
    case '.': return 16;
    case 'P': return 18;
    case 'S': return 19;
    case 'U': return 20;
    case 'R': return 21;
    case 'A': return 22;
    case '!': return 23;
    case 'L': return 24;
    case 'I': return 25;
    case 'N': return 26;
    case 'T': return 27;
    case 'E': return 28;
    case 'F': return 29;
    case 'X': return 30;
    case 'O': return 0;
    default: return 17;
    }
}

/* the row's word, twice the 3 x 5 glyphs; RAM's M 5 wide (a 3-wide M reads as an H) */
static const u8 WIDE_M[5] = {17, 27, 21, 17, 17};

static int letter_w(char ch)
{
    return ch == 'M' ? 5 : ch == '!' ? 1 : 3;
}

static int put_num(char *b, int n, u32 v)      /* decimal, no leading zeros */
{
    char t[10];
    int k = 0;
    do {
        t[k++] = (char)('0' + v % 10u);
        v /= 10u;
    } while (v && k < 10);
    while (k)
        b[n++] = t[--k];
    return n;
}

static int percent(char *b, int n, int pm_or_pct, int is_pm)
{
    if (pm_or_pct < 0) {
        b[n++] = '-';
        b[n++] = '-';
        return n;
    }
    u32 p = is_pm ? ((u32)pm_or_pct + 5u) / 10u : (u32)pm_or_pct;
    return put_num(b, n, p > 999u ? 999u : p);
}

/* row R (0 CPU, 1 RAM) with V = {figure, peak} into IMG */
static void big_row_img(u8 *img, int r, const int *v)
{
    for (int k = 0; k < 384; k++)
        img[k] = 0;
    static const char *const NAME[2] = {"CPU", "RAM"};
    for (int i = 0, x = 1; i < 3; i++) {
        char ch = NAME[r][i];
        int w = letter_w(ch);                   /* RAM's M 5 wide: a 3-wide M reads as an H */
        big_glyph(img, r, x, 3, ch == 'M' ? WIDE_M : GLYPH[gi(ch)], w);
        x += 2 * w + 2;
    }
    char b[4];
    int n = percent(b, 0, v[0], 0);
    for (int i = 0; i < n; i++)
        big_glyph(img, r, FIG_END - 8 * (n - i), 3, GLYPH[gi(b[i])], 3);
    int pct = v[0];
    int fill = pct < 0 ? 0 : pct >= 100 ? BAR_W : (pct * BAR_W + 50) / 100;
    for (int k = 0; k < BAR_W; k++) {
        if (k < fill)
            for (int t = 4; t <= 11; t++)
                bpx(img, r, BAR_X0 + k, t);
        else if (!(k & 1))
            bpx(img, r, BAR_X0 + k, 11);        /* the dotted floor */
    }
    if (r == 0 && pct >= 0 && v[1] >= 0) {      /* CPU's 3 s peak tick, past the bar's height both ways */
        int x = BAR_X0 + (v[1] >= 100 ? BAR_W - 1 : v[1] * BAR_W / 100);
        for (int t = 2; t <= 13; t++)
            bpx(img, r, x, t);
    }
}

/* band K's image into B, within its own rows. The port has no partial updates:
 * every put is whole, no sender bookkeeping. */
static void big_put(u8 *b, int k, const u8 *img)
{
    int y0 = BAND_Y0[k], y1 = y0 + BAND_H[k], p0 = y0 >> 3;
    for (int p = p0; p <= (y1 - 1) >> 3; p++) {
        u8 mask = 0;
        for (int y = 8 * p; y < 8 * p + 8; y++)
            if (y >= y0 && y < y1)
                mask |= (u8)(0x80u >> (y & 7));
        for (int x = 0; x < 128; x++) {
            u8 *q = b + 8 * x + p;
            *q = (u8)((*q & ~mask) | (img[3 * x + p - p0] & mask));
        }
    }
}

/* the meter up or just gone: the heap walked as it comes and then once a second
 * (nothing else reads it while the meter is down) */
static void __attribute__((noinline)) big_heap(u32 f)
{
    if (mtr_on && (!big_was || f - heap_at >= 2u * WINDOW)) {
        heap_walk();
        heap_at = f;
    }
}

/* ... and its redraws: one full redraw at its coming and at its going, a
 * quarter-second full redraw between (the port draws the whole box every time) */
static void __attribute__((noinline)) big_poll(void *screen, u32 f)
{
    u32 big = mtr_on ? 1u : 0u;
    if (big != big_was) {                       /* come or gone: one full redraw */
        big_was = big;
        draw_next = f + REDRAW;
        SET_DIRTY(screen);
    } else if (big && (int)(f - draw_next) >= 0) {
        draw_next = f + REDRAW;
        SET_DIRTY(screen);                      /* the quarter-second update */
    }
}

/* The UI loop's redraw test, every pass (the hook at the POLL site): the
 * windows; the 2 s VOICE hold that opens the meter; with the meter up its
 * quarter-second update and a full redraw when it comes and when it goes. */
void mtr_poll(void *screen)
{
    if (MTR[MTR_MAGIC_W] != MTR_MAGIC) {        /* the first poll of a boot: the block as the
                                                 * loader left it (zeros; the check is
                                                 * belt-and-braces) */
        for (int k = 1; k < MTR_WORDS; k++)
            MTR[k] = 0;
        mtr_cpu = -1;
        cpk = -1;
        MTR[MTR_MAGIC_W] = MTR_MAGIC;
    }
    u32 f = FRAMES;
    if (mtr_voice_down && !mtr_on && f - mtr_voice_at >= HOLD_FRAMES) {
        mtr_on = 1;                             /* VOICE held 2 s: the meter up */
        mtr_voice_down = 0;                     /* the press is the meter's now */
        eat_hi |= 1u << (K_VOICE & 31u);        /* its release and repeats are swallowed with it */
        mtr_opens++;
    }
    if (!w_at || f - w_at >= WINDOW) {
        cpu_window();
        w_at = f ? f : 1u;
    }
    peak(&MTR[MTR_CPK], &MTR[MTR_CPK_AT], pct_of_pm(mtr_cpu), f);
    u32 up = mtr_on | big_was;                  /* the meter up, or just gone */
    if (up) {
        big_heap(f);
        big_poll(screen, f);
    }
}

/* After stock's screen (the hook at the screen draw's jsr): the meter's box
 * while it is up, painted whole onto the canvas stock just drew the page into. */
void mtr_draw(void *canvas)
{
    u8 *b = CANVAS_BUF(canvas);
    u8 img[384];
    int v[2][2];
    v[0][0] = pct_of_pm(mtr_cpu);
    v[0][1] = cpk;
    v[1][0] = heap_pct();
    v[1][1] = -1;                               /* RAM: no peak tick */
    for (int r = 0; r < 2; r++) {
        big_row_img(img, r, v[r]);
        big_put(b, r, img);
    }
    mtr_draws++;
}

/* The three hook wrappers: each stands in for a stock call at its site, with the
 * site's own stack arguments -- the firmware's convention (arguments on the
 * stack, result in d0, d0/d1/a0/a1 scratch, d2-d7/a2-a6 preserved, the caller
 * cleans up), which m68k-linux-gnu-gcc keeps. d0 leaves as stock's would; the
 * site's arguments are left for the site to pop, as stock leaves them. */

#define IT_DROP 0xFFu                           /* the item type stock's dispatch skips */

/* The POLL site (0x4002E464, was: jsr the baseline's redraw wrapper): the
 * meter's poll, then the stock test the wrapper ends in -- a redraw this poll
 * asked for is seen by the same pass. */
u8 mtr_poll_hook(void *screen)
{
    mtr_poll(screen);
    return POLL_TARGET(screen);
}

/* The SCREEN site (0x4002E4CA, was: jsr SCREEN_DRAW): stock's screen draw, then
 * the meter's box onto the canvas it drew the page into. */
u32 mtr_screen_hook(void *screen, void *canvas)
{
    u32 d0 = SCREEN_DRAW(screen, canvas);
    if (mtr_on)
        mtr_draw(canvas);
    return d0;
}

/* The UI queue's receive site (0x4002F17E, was: jsr the queue's receive): every
 * item through the meter's key policy first; a dropped item's type becomes
 * IT_DROP, which stock's dispatch loop skips. */
u32 mtr_pop_hook(void *queue)
{
    u32 it = UI_POP(queue);
    if (it) {
        u8 *item = (u8 *)it;
        if (mtr_key(item))
            item[0] = IT_DROP;
    }
    return it;
}