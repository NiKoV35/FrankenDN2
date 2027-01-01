# FrankenDN2

**FrankenDN2 ports the Digitakt II's sampler workflow and more to the Elektron Digitone
II, it was built for personal use and to have a controlled mod project at hand: six sample Machines, recording and resampling, and 42-channel USB audio,
alongside the DN2's stock synth Machines, custom and selected community mods — rebuilt from your own official OS files.**

FrankenDN2 is our own port and build chain; the upstream research and tooling
it derives from is credited under [Credits and licence](#credits-and-licence).

**V1.6 is the current release — hardware-confirmed 2027-01-01.** V1.6 = V1.5
+ **switchfix** (the sample-to-native machine-switch display fix: parameters
stay on screen after switching from a sample Machine to a native one — no
page round trip needed, and stock's two-press machine-menu flow is
preserved); everything in V1.5 carries over byte-identical — see
[What's in V1.6](#whats-in-v16). `python3 build.py` (V1.6 is the default
`--target`; pass your official OS files) builds it and gates it against
`releases/v1.6.json`; the owner-executed verification record is the
[V1.6 hardware protocol](docs/releases/v1.6-hardware-protocol.md).
V1.5 is hardware-confirmed 2026-12-31 (owner: "everything is now ok with
lfowaves") and stays the preferred recovery medium.

## What's in V1.6

V1.6 carries the R028 base — the fixed armio/dn2-dt2-firmware-research
R027/R028 stage output — plus eleven mods: V1.5's ten carry over
byte-identical and **switchfix** is the only new surface.

| Feature / mod | What it does | Source |
| --- | --- | --- |
| **Six sample Machines** | The Digitakt II sampler workflow on the DN2: ONESHOT, WERP, STRETCH, REPITCH, GRID and SLICE — mono and stereo samples, chromatic playing, p-locks, slice editing and the SLICES trig mode ([details](#what-you-get)). | R028 base |
| **SEM filter** | A seventh filter type based on Faust's Oberheim state-variable model: low-pass → notch → high-pass with band-pass at TYPE 127, with its computed response and LP · NOTCH · HP icons on the FILTER page ([SEM filter guide](docs/sem-filter.md)). | R023–R027 research |
| **Recorder** | Recording and resampling with source selection, normalization, trimming, auditioning, saving to +Drive and optional track assignment ([Recorder guide](docs/recorder.md)). | R028 base |
| **42-channel USB audio** | Class-compliant USB audio: the main mix, all 16 stereo tracks, three stereo effect returns and the physical inputs available to the computer separately. | R028 base |
| **Sample storage setup** | Initializes the DN2's hidden flash capacity as sample storage — Elektron Transfer reports about 20 GB available on the tested DN2 ([setup guide](docs/samples.md#sample-storage-setup)). | R028 base |
| **Slice and sample persistence** | Slice grids and the preselected sample survive sample-Machine switches (e.g. ONESHOT → WERP) and cold starts. | R028 base |
| **Sample-browser popup fix** | The sample browser popup opens on the D-turn after a sample load — before the fix it stayed dead after every load until a MOD → SYN page round-trip. | R028 base |
| **+12 dB sample gain** | Sample Machines play back +12 dB hotter by default (R028's DSP section 7 patch). | R028 DSP |
| **sysmeter** | The dn2-wishes SYSTEM METER port (CPU + RAM scope): a 2-second hold on **VOICE** opens a CPU/RAM overlay — CPU load over the last half second with a 3 s peak tick, and the main heap's used share — **NO** closes it, page keys close and go on to stock, PLAY/STOP pass; every other key and knob item is dropped while it is up; off after every power-on. Reads the baseline's own CPU-accounting counters — no new hooks on the audio path. | [dn2-wishes](https://github.com/w0ts/dn2-wishes) |
| **directjump** | A pattern cued in the PTN view starts at the next step, from the playing pattern's position — toggle with UP/DOWN in the PTN view, saved with settings. | [dnfw](https://github.com/angellinares/dn2_firmware_explore) |
| **midiarp** | The arpeggiator on MIDI tracks: the ARPEGGIATOR menu opens on MIDI tracks and an arp-enabled MIDI track's notes play through the arpeggiator, recorded as MIDI. | [dnfw](https://github.com/angellinares/dn2_firmware_explore) |
| **reloadconfirm** | Opt-in YES/NO confirmation before FUNC + NO reloads the pattern (SETTINGS > PERSONALIZE > RELOAD CONFIRM; off by default — stock behavior). | [dnfw](https://github.com/angellinares/dn2_firmware_explore) |
| **lfolength** | The LFO ONE/HALF fix: those trig modes run one cycle / half a cycle from the start phase and hold the value they reached — on audio and MIDI tracks. | [dnfw](https://github.com/angellinares/dn2_firmware_explore) |
| **groupsep** | A separator line between the DN2 and DT2 machine groups in the machine list. | FrankenDN2 original |
| **uileds** | The [UP]/[DOWN] arrow LEDs light magenta in the PTN pattern view and in bank selection. | FrankenDN2 original |
| **sampfix** | Turn-SAMP context-layer fix: the first D-encoder turn on SAMP opens the context layer (all RAM samples and banks) on sample-based Machines — before the fix it only scrolled the sample list. | FrankenDN2 original |
| **plockfix** | Parameter-lock display fix: the locked-value display persists while a trig pad is held — before the fix the screen escaped back to the default display on every parameter move while locking a trig (all pages, all machines; introduced in the V1.1 line, fixed by reverting sampfix's Fix A busy-clear). | FrankenDN2 original |
| **lfowaves** | Seven new LFO waveforms after RAND — **STEP, PULS, NOIS, TRAP** and three swappable wavetables **WTB1–3** (their default content ships inside the image) — with waveform-derived glyphs on the LFO page and the renamed SPH controls (**STPS / WDTH / TYPE / SLOP / POS**; three POS knobs for the wavetables). Upstream hardware-passed 2026-09-17 (dnfw's `lfo-waves`/`lfo-waves2`); FrankenDN2 places the hardware-passed blob byte-identical (Approach A) on the R028 base via the six-extent copier. | [dnfw](https://github.com/angellinares/dn2_firmware_explore) |
| **switchfix** | The sample-to-native switch display fix: after switching from a sample-based Machine to a native one (e.g. ONESHOT → FM TONE), the parameter page stays on screen — before the fix it went blank and returned only after a page round trip (e.g. FILTR → SYN) — while stock's two-press machine-menu flow (first press commits, second dismisses) is preserved. Non-sample-to-native switches keep stock behavior exactly. | FrankenDN2 original · hardware-confirmed 2027-01-01 |

The "byte-identical" placement carries the record's two documented deltas:
the 168 B sanctioned parameter-table fill bakes and the one-byte getShortName
replay adaptation (the bound immediate at blob offset 0xA7F, retargeted to
the R028 parent's widened #368). On the image side the spec also carries
three relocated-table count adaptations: R028's bootstrap relocates the live
parameter table at boot (0x4033259c → 0x47a58000), so the stock-VA WAVE
count records are dead copies on this base — the three 06→0d edits are
mirrored onto the relocated source records (added after the owner's
2026-12-31 hardware report: glyphs live, shape list ended at RAND).
`releases/v1.6.json` and `port/mods/specs_v15/SOURCE.json` (loaded unchanged by V1.6) carry the detail.

## Releases

The V1.x line is the current release series; every build is gated
byte-for-byte against its committed manifest.

| Release | Manifest | Status |
| --- | --- | --- |
| **V1.0** | [v1.0.json](releases/v1.0.json) | rc · hardware confirmation pending |
| **V1.1** (V1.1d) | [v1.1d.json](releases/v1.1d.json) | hardware-confirmed 2026-12-28 |
| **V1.2** | [v1.2.json](releases/v1.2.json) | hardware-confirmed 2026-12-28 · preferred recovery medium |
| **V1.3** | [v1.3.json](releases/v1.3.json) | hardware-confirmed 2026-12-29 · superseded by V1.4 · preferred recovery medium |
| **V1.4** | [v1.4.json](releases/v1.4.json) | hardware-confirmed 2026-12-30 · superseded by V1.5 · preferred recovery medium · the p-lock fix (`plockfix`: V1.3 minus the sampfix Fix A busy-clear) · [protocol](docs/releases/v1.4-hardware-protocol.md) |
| **V1.5** | [v1.5.json](releases/v1.5.json) | hardware-confirmed 2026-12-31 · superseded by V1.6 · preferred recovery medium · V1.4 + lfowaves (dnfw's LFO-waves mod: seven new LFO waveforms + three default wavetables) · [protocol](docs/releases/v1.5-hardware-protocol.md) |
| **V1.6** | [v1.6.json](releases/v1.6.json) | **current release** · default `--target` · hardware-confirmed 2027-01-01 · V1.5 + switchfix (the sample-to-native machine-switch display fix) · [protocol](docs/releases/v1.6-hardware-protocol.md) |

> [!IMPORTANT]
> **USB audio is untested for heavy or long term work on the current releases.** Please report bugs or fixes.

R028 base is owner-tested and built on the donor R027 release from armio/dn2-dt2-firmware-research:
the owner verified R028's popup fix,
sample persistence and +12 dB gain on hardware, and earlier reports cover R025's
audio (no timing capture yet) and R026/R027's SEM displays. It retains R022's sample
autosave and SYN sample-menu fixes, whose hardware confirmation is still pending,
and the earlier sampler, MIDI-control, SLICE persistence and cold-start
fixes, plus R013's explicit sample-storage setup. Formatting, restart, Transfer
capacity and post-format sample uploads passed on-device checks on R013.
Supply your own official Digitone II OS 1.11 and Digitakt II OS 1.16 files;
no private sample bank or factory sample library is needed.

The DN2 already contains the physical flash capacity. Stock firmware does not
expose this area as sample storage. FrankenDN2 initializes a sample filesystem there;
Elektron Transfer reported about **20 GB** available on the tested DN2.

This repository distributes **source, build recipes and research only**. Firmware
images and sample audio are not included. Builds happen locally; add your own
playable samples through Transfer after installation.

[**Build in your browser**](https://nikov35.github.io/FrankenDN2/)
— choose a V1.x release when available, select both OS files, build locally, download.
[Browser guide](docs/browser.md).

[Sample loading](docs/samples.md) · [Recorder](docs/recorder.md) ·
[USB audio](#usb-audio-routing) · [Build](#build) ·
[Release manifest](releases/v1.6.json)

## First installation, step by step

> [!WARNING]
> **First-time sample storage may need setup.** If Transfer shows zero capacity
> or cannot upload samples, see [sample-storage setup](docs/samples.md#sample-storage-setup).
> **SYSTEM → FORMAT SAMPLES erases the sample area**, including existing samples,
> SLICE-grid companion files and other mods' data there. Back up first and restart after formatting.
> Existing users with working sample storage do not need to format it. Do not
> substitute stock FORMAT +DRIVE or a reset command.

1. Back up projects, Sounds and samples. Keep the official DN2 recovery OS.
2. Open the [FrankenDN2 site](https://nikov35.github.io/FrankenDN2/), select
   your official **DN2 OS 1.11** and **DT2 OS 1.16** files (the site selects
   the newest release by default — V1.6), choose **Build firmware**, then
   download the verified **V1.6** `.syx`.
3. Install that file with Elektron Transfer using its OS update workflow.
   Let installation finish, then boot the DN2 into normal playing mode.
4. If sample uploads already work, skip formatting. If sample storage needs
   setup, stop playback/transfers, close Transfer, and open
   **SETTINGS → SYSTEM → FORMAT SAMPLES**. **YES erases the sample area,
   including other mods' data there; NO cancels.** Do not use FORMAT +DRIVE.
5. If you formatted, keep power connected until **SAMPLES FORMATTED /
   SWITCH OFF / ON DN2** appears, then switch off and back on. Reconnect
   Transfer and verify Samples reports nonzero capacity.
6. In Transfer **EXPLORE → Samples**, upload a WAV file or folder.
7. On the DN2, press **VOICE twice** from a track page to open Sample Manager.
   Browse **+DRIVE**, select the file and choose **LOAD TO PROJECT**.
8. Choose a sample Machine with **FUNC + SYN**, assign the loaded sample with
   **SYN → SAMP**, and play it. **Save the project** to preserve that checkpoint
   for explicit reload.

The [sample guide](docs/samples.md) covers backups, confirmation, loading,
preview and troubleshooting in detail.

## What you get

### Six sample Machines

| Machine | Main purpose |
| --- | --- |
| **ONESHOT** | Direct sample playback for drum hits, pitched sounds and loops. |
| **WERP** | Tempo-following playback with segment size and segment-mode controls. |
| **STRETCH** | Granular time stretching with pitch control. |
| **REPITCH** | Tempo matching through playback-rate and pitch changes. |
| **GRID** | Divide a sample into evenly spaced slices for rhythmic rearrangement. |
| **SLICE** | Play and edit individual slice boundaries within a sample. |

The sample Machines share the DN2 with **FM TONE, WAVETONE, FM DRUM and
SWARMER**, using the instrument's existing voice-allocation controls.

- **Mono and stereo samples**, chromatic keyboard playing and live playback
  controls, including tuning, loop position, length and sample level.
- **Waveform views and DT2 parameter graphics**, with sample browsing from SYN
  and a separate Sample Manager.
- **Slice editing and performance:** editable boundaries, slice-grid creation,
  linear/random slice locks and **SLICES trig mode** for GRID/SLICE.
- **DN2 sequencing and modulation integration**, including parameter locks and
  the existing voice-allocation controls.
- **Recording and resampling**, with source selection, normalization, trimming,
  auditioning, saving to +Drive and optional track assignment.
- **Class-compliant USB audio:** the main mix, all 16 stereo tracks, three stereo
  effect returns and physical inputs available to the computer separately.

### SEM filter

armio/dn2-dt2-firmware-research R027 adds **SEM** to every track's filter list, next to the stock filters. It
follows Faust's Oberheim SEM-style state-variable model: **TYPE 0** low-pass,
**63** notch, **126** high-pass, smooth blends in between, and **127** band-pass.
FREQ, RESO, the filter envelope, keytracking and modulation work as on the stock
filters. SEM is available on every Machine. The FILTER page draws SEM's computed response and shows LP · NOTCH · HP
on the TYPE control. See the [SEM filter guide](docs/sem-filter.md).

## Getting around

From a normal track page, plain **VOICE** cycles through three views:

| Action | View or function |
| --- | --- |
| Press **VOICE** once | Voice Setup / voice allocation |
| Press **VOICE** again | Sample Manager |
| Press **VOICE** a third time | Recorder |
| **FUNC + VOICE** | Existing unison shortcut |
| **FUNC + SYN** | Machine selection, including the sample Machines |
| Turn **SAMP** on SYN | Project sample browser |

### Load and play a sample

1. Use **Elektron Transfer → EXPLORE** to send your audio files or folders to the
   DN2's +Drive. Wait for the transfer to finish.
2. Open **Sample Manager** with two VOICE presses. Browse +DRIVE, mark samples,
   open actions with **RIGHT**, then choose **LOAD TO PROJECT**.
3. Select a sample Machine on the destination track. Turn **SAMP**, choose a
   loaded sample and press **YES**. For a first ONESHOT check, use PLAY FWD,
   STRT 0, LEN 120 and an audible sample level on an unmuted track.
4. **Save the project** after loading and assigning samples.

Transfer stores files on +Drive; project loading makes them available to the
Machines; assignment chooses which sample a track plays. These are separate
steps. You can also enter +Drive from the SYN SAMP list with **FUNC + YES** for
quick assignment.

Use your own audio files, such as WAV. Manual conversion before Transfer is not
required for this workflow; Transfer performs its own audio-format conversion.
For tempo-following loops, set BARS to the sample's actual bar length.

See [loading your own samples](docs/samples.md) for folder navigation, preview,
assignment and troubleshooting.

### Sampler controls and slice grids

Both SYN pages support native copy, paste, clear/undo and randomize actions.
**FUNC + TUNE** snaps by octaves. Held-trig edits use each target Machine's own
parameter range, including mixed sampler Sound locks.

The eight SYN controls on sample Machines use **CC 40–47**, or
**NRPN MSB 1 / LSB 73–80**, on the track's MIDI channel. **SAMP CC 43** selects a
slot within its current bank; **NRPN 1:76** selects absolute project position
0–1023. Stock Machine mappings remain unchanged.

Save the project after creating or editing a SLICE grid. Grids survive reload
on the same DN2 using companion files on +Drive. **Native Sound/project exports
do not include those files**, so an export alone is not a complete backup of
slice edits. See [slice-grid persistence](docs/samples.md#slice-grid-persistence).

### Record, trim and save

Open Recorder on the third VOICE page. Select **SRC MAIN** to resample the main
mix, or choose an available physical-input, USB or individual-track source.
Arm with **H/ARM** and use **YES** to start and stop recording.

On the trim page, **E/H** set start/end, **F** zooms, **G** pans and
**FUNC + YES** auditions the selected range. Press **YES** to name and save the
sample to the +Drive `recorded` folder. Assign it when prompted, or press **NO**
to keep the file without assigning it. Save the project to retain assignments.

MAIN recording, saving and Recorder reopening have been confirmed on hardware.
Validation of every source and exact trimmed-file comparison remains incomplete.
The [Recorder guide](docs/recorder.md) covers the full workflow and its limits.

## USB audio routing

Select **USB AUDIO/MIDI** in the DN2's USB configuration, then choose Digitone II
as your DAW's audio input. The interface exposes **42 capture channels at
48 kHz / 24 bit**, arranged as 21 stereo pairs. Enable the pairs you need in the
DAW's input configuration.

| DAW input pair | Signal from DN2 |
| --- | --- |
| **1/2** | Main stereo mix |
| **3/4–33/34** | Tracks 1–16, one stereo pair per track |
| **35/36** | Delay return |
| **37/38** | Reverb return |
| **39/40** | Chorus return |
| **41/42** | Physical inputs |

Track **n** uses channels **2n+1 / 2n+2**: track 1 is 3/4, track 2 is 5/6,
and track 13 is 27/28.

Individual track pairs exclude the shared effect returns. To capture a
multitrack arrangement with those effects, record the track pairs and the
separate DELAY, REVERB and CHORUS pairs. MAIN already contains the mixed effects.

The computer-to-DN2 USB return remains **stereo**. The 42 channels describe
capture into the computer, not 42 independent return channels. Host buffer
settings affect latency; exact end-to-end USB latency has not been measured.
See the [USB guide](docs/usb-research.md) for R011's changes and validation scope.

## Private inputs

The V1.x releases build from these two exact local
inputs. The builders verify their sizes and SHA-256 hashes against the
committed release manifests.

| Input | Purpose |
| --- | --- |
| Official **Digitone II OS 1.11 `.syx`** | Recipient firmware |
| Official **Digitakt II OS 1.16 `.syx`** | Donor Machine code and UI assets |

## Build

**The V1.x releases build in the browser on the [FrankenDN2
site](https://nikov35.github.io/FrankenDN2/)**; The command-line builder below reproduces the V1.x
releases — the default `--target` is **V1.5**. Historical R023–R028
sources (SEM kernel, SHARC adapters, ColdFire revisions, the R028
popup/persistence and gain patches) are wired into `build.py` — see
[port/sem-filter](port/sem-filter/README.md) and
[port/sampler-fixes](port/sampler-fixes/README.md).

Use macOS or Linux with Python 3.12+, Git, curl, Rust/Cargo, GNU Make, a host C
compiler, Clang's preprocessor and zlib development headers. See
[tool setup](port/tools/README.md) for the pinned dependencies. Flash using official Transfer app.

### 1. Get the source and Python dependencies

```sh
git clone https://github.com/NiKoV35/FrankenDN2.git
cd FrankenDN2
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

### 2. Check your private inputs

Replace the example paths with your local files:

```sh
python tools/check_inputs.py \
  --dn2 ../Digitone_II_OS1.11.syx \
  --dt2 ../Digitakt_II_OS1.16.syx
```

Resolve any missing-input or hash error before continuing. This check does not
change the input files.

### 3. Build the toolchain and V1.x (or historical R0xx)

```sh
python port/tools/bootstrap.py --prefix .toolchain --jobs 4
python build.py \
  --target V1.5 \
  --dn2 ../Digitone_II_OS1.11.syx \
  --dt2 ../Digitakt_II_OS1.16.syx \
  --out ../builds/FrankenDN2-V1.5.syx
```

The output must be **outside this repository**. 
Existing outputs are never overwritten. Intermediate
firmware and diagnostic logs stay in the private temporary directory printed by
the builder. Nothing is flashed automatically.

The builder verifies MAIN, DSP and complete SysEx identities. The
[R028 manifest](releases/r028.json) records the current output identity,
source-reproduction results and hardware
validation limits.

The verification discipline is the same everywhere: every release's manifest
pins its output identities (sha256 + byte counts), the CLI builder fails on
any mismatch instead of writing a file, and the browser builder checks both
the OS inputs and the finished build byte-for-byte against the committed
manifest before offering the download. The browser recipes are generated
locally by `tools/build_recipes.py`, sha-gated against the manifests and
committed; CI only stages them and refuses to stage a recipe that drifts from
its manifest. [The browser guide](docs/browser.md) covers the site's trust
model.

## Credits and licence

FrankenDN2's browser build engine and base-recipe research derive from
[armio/dn2-dt2-firmware-research](https://github.com/armio/dn2-dt2-firmware-research)
(AGPL-3.0) — the credited upstream lineage whose
[R027 browser patcher](https://armio.github.io/dn2-dt2-firmware-research/)
FrankenDN2's builder grew from.

This project builds on the DN2 research and `dnfw` tooling from
[angellinares/dn2_firmware_explore](https://github.com/angellinares/dn2_firmware_explore),
with firmware container tooling from
[mischa85/elektron-firmware-tool](https://github.com/mischa85/elektron-firmware-tool).
Credit to the upstream authors and contributors for that foundation.

The [source attribution](THIRD_PARTY.md) lists component credits, licences and
additional research dependencies. Source licence: **AGPL-3.0-or-later**, with
component notices retained. This project is independent of Elektron; the source
licence does not grant rights to Elektron's firmware or private sample audio.

Built with Claude Code from Anthropic using a local LLM model.
