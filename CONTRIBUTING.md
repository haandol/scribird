# Contributing to Scribird

Issues and pull requests are both welcome. This document covers what you need to build,
test, and get a change merged.

Before touching the capture or transcription path, read the
[architecture invariants](./AGENTS.md#architecture-invariants) in `AGENTS.md`. Each one was
established by measurement, and undoing one reintroduces a bug that is hard to notice —
usually a bug that produces *silence* rather than an error.

## Running the app in Xcode or from the command line

The [file transcription guide](mcp/README.md) covers the app, headless CLI and MCP
adapter. Run its tests without audio hardware or network calls:

```bash
swift test --filter 'FileTranscriptionCommandTests|FileTranscriptArchiveTests|FileTranscriptionViewTests'
uv run --project mcp --frozen python -m unittest discover -s mcp/tests -v
```

Integration cases are opt-in. Generate a non-identifying English fixture with
`say`, convert it to MP3 with a locally installed `ffmpeg`, and set
`SCRIBIRD_FILE_FIXTURE` to its absolute path. The expected speech is:
“This is a local audio transcription test. The project meeting starts tomorrow
morning. Please save the final transcript.” Install the English Speech model before
testing. `mcp/tests/test_stdio.py` also exercises sibling `sample.wav`, `sample.m4a`,
`sample.aiff`, `sample.caf`, `silence.wav`, and `korean.mp3` when present; the Korean
fixture should include “프로젝트” and “마지막”. Build the current bundle before MCP
integration tests. Keep generated audio and results under ignored `build/`.

Set `SCRIBIRD_FILE_SCREENSHOTS` to an ignored output directory to render the file
window and its entry point in both languages. These captures do not focus a window.

Video integration tests use `SCRIBIRD_VIDEO_FIXTURE_DIR` with generated `offset.mp4`
and `offset.mov` (12 seconds, English fixture audio delayed by 2 seconds),
`no-audio.mp4` (video only), and `two-tracks.mp4` (silent first audio track, audible
second track). The timeline writer also has deterministic sample tests for gaps,
overlap and trimming. Fixture generation may use local ffmpeg; the app and MCP do
not require ffmpeg at runtime.

Qwen3 integration tests require a prepared runtime and cached model. Set
`SCRIBIRD_QWEN_TESTS=1`, `HF_HUB_OFFLINE=1`, and `SCRIBIRD_QWEN_PYTHON` to the prepared
Python executable alongside the fixture variable. Prepare/download with a normal
CLI Qwen3 call before testing; the opt-in tests must run offline. The bundled Qwen3
runtime comes from `runtime/qwen/` and its `uv.lock`, without including `.venv` or
model weights in the app. Model and feature-extractor provenance is recorded in
[`runtime/qwen/README.md`](runtime/qwen/README.md).

The [MCP control guide](mcp/README.md) covers live recording, settings and archive
reads. Live controls must call the running app's existing recorder/settings over the
private Unix socket; never start a separate live recorder or edit only its plist.
Return failed changes as errors and retain existing output, including same-second
session-folder collisions. Run the transport integration with generated in-memory
capture/transcription sources, without microphone access or network requests:

```bash
SCRIBIRD_MCP_INTEGRATION=1 swift test --filter MeetingRecorderLifecycleTests
uv run --directory mcp --frozen python -m unittest discover -s tests -v
```

`test_mcpStdioClient_controlsRealRecorderOverUnixSocket` launches a real Python MCP
client/server against a Swift control socket and the normal recorder. Only speech and
capture are replaced. It verifies bilingual selection, language switches, same-second
session rotation, saved-file reads and rejected state changes. Hardware-switch tests
are separate; use `bash scripts/check-swift-tests.sh` when other work needs the
Mac's audio devices left in place. Selector assertions still run. Transcript tools
return text to the configured client.

Scribird is a Swift Package with no external dependencies. The required macOS and Swift
versions are declared in `Package.swift`.

```bash
swift build -c debug   # compile with actor data-race checks enabled
swift test             # STT fixture and device tests need local resources
./build.sh release     # produce and sign build/Scribird.app
./install.sh           # release-build, then install into /Applications
```

The diarization plugin for Claude Code and Codex under [`plugin/`](./plugin/README.md) is separate from the app and has
its own suite, which needs neither the toolchain nor AWS:

```bash
cd plugin/scribird-diarize/skills/multi-speaker-diarize
/usr/bin/python3 -m unittest discover -s tests
```

### Agent workflows

The skills keep task boundaries in their entrypoints and load detailed instructions
only for the current stage. The installed report writer owns report composition;
the app/MCP and bundled helpers own parsing, calculation and external operations.

| Task | Entry point |
| --- | --- |
| Saved meeting notes | [summarize-scribird-meetings](.agents/skills/summarize-scribird-meetings/SKILL.md): archive MCP reads and direct summary/report-data authoring. |
| Optional speaker separation | [multi-speaker-diarize](plugin/scribird-diarize/skills/multi-speaker-diarize/SKILL.md): approved legacy-source AWS batch analysis, local merge and evidence-based naming. |
| Release work | [prepare-scribird-release](.agents/skills/prepare-scribird-release/SKILL.md): candidate/version, Korean notes, validation/package and requested publication. |

Keep these responsibilities separate when changing skills. Preserve the shared
diarization skill's Claude/Codex frontmatter and its original-data/upload boundaries.
Validate linked resources and existing helpers; phrase/word-count checks alone do
not establish that the workflow preserves the user's intent.

When running the Scribird app:

- **Run it as a bundle, not as a bare executable.** macOS ties permissions (TCC) to the
  bundle identifier, so `swift run` can never obtain microphone or audio-capture permission.
  Use `./build.sh release && open build/Scribird.app`.
- **Restart an already-running copy** after `./install.sh` — replacing the bundle on disk
  does not affect the running process.

### Signing

`build.sh` looks for a `Developer ID Application` or `Apple Development` certificate in your
keychain, overridable with `SIGN_IDENTITY`:

```bash
SIGN_IDENTITY="Apple Development: you@example.com (XXXXXXXXXX)" ./build.sh release
```

Without a certificate it falls back to ad-hoc signing. **The app still builds and runs, but
system-audio capture silently yields silence** because ad-hoc signing leaves
`TeamIdentifier` empty and the process tap never prompts. If you are working on the
system-audio path, you need a real certificate — a free Apple Developer account provides an
`Apple Development` one.

## ADR-first workflow

Design decisions are recorded in the repository's ADR index, and the ADR comes **before** the code.

- **Behavior changes** — update the relevant ADR first, then bring the code to it in the
  same commit. That includes changing a requirement value even when it looks like a one-line
  constant edit, because such a number is a contract the ADR keeps, not a tuning knob. The
  deciding question: would a developer changing this value at will be violating a
  requirement?
- **Bug fixes, refactors, docs, formatting** — no ADR needed. A structural change that does
  not alter behavior is scoped by the pull request itself.
- **New areas** — write the ADR directly. Follow the authoring rules kept with the ADR
  index for what belongs in one and what does not.

The ADR body records *why*, the alternatives that were rejected, and the requirement
contract the result must honor. It never carries file paths or function names, and code
never carries ADR IDs — the two are located by reading and searching, so that renumbering an
ADR doesn't force a code change and vice versa.

## Testing

### Automated checks

```bash
bash scripts/check-swift-tests.sh   # macOS 26+, no default-device switches
bash scripts/check-python-tests.sh # MCP, diarization plugin, agent harness, Qwen worker
```

The Swift script forwards arguments, for example `--filter AudioRecorderTests`.
It builds and runs the suite once, including the measured audio regressions; there
is no need to precede it with `swift build` or repeat the audio harness after a full
run. It excludes only `AudioDeviceSwitchNotificationTests`, which changes the real
output device. Existing model, fixture and screenshot opt-ins still apply. Run
`swift test --filter AudioDeviceSwitchNotificationTests` separately when changing
devices is safe; machines without two output devices report skips.
Catalog checks also report skips when their input/output devices are absent;
preference persistence and warning tests use fixed device IDs and still run.

The Python script uses `uv` and frozen lockfiles. Its first run may download Python
dependencies; unit tests mock network and model calls. Qwen worker tests install only
the `test` dependency group into `build/qwen-test-venv`, leaving the full runtime's
`.venv` available for local inference. They use real audio I/O and resampling
libraries with a stubbed MLX loader; they do not establish model accuracy.

GitHub Actions runs these scripts in parallel jobs on macOS 26 (Swift) and Linux
(Python) for pull requests and pushes to `main`. The macOS job also prepares the
MCP client and enables the existing `SCRIBIRD_MCP_INTEGRATION=1` socket test in the
same Swift run. Python downloads are cached by lockfile, and a newer run on the
same PR or branch cancels the older run. Swift cases remain serial because some
tests share preferences and AppKit state. CI disables the IDE index store while
keeping debug actor checks enabled. Hardware and cached-model smoke tests
remain separate from CI.

### Test conventions

Tests live in `Tests/ScribirdTests/` and run with `swift test`. Name methods
`test_<behavior>_<expectedResult>()`. Keep them deterministic — no sleeps, no real audio
hardware, no network.

Two conventions matter more here than coverage does:

- **Encode the measured failure, not a synthetic one.** Where a decision came from an
  observation — confidence values, dBFS levels, buffer layouts — feed those exact numbers
  in. A test built on invented input passes without proving the rule is needed.
- **Verify the test discriminates.** After writing a test for an invariant, break that
  invariant in the source and confirm the test fails. Several tests here initially passed
  against deliberately broken code, because the input did not actually exercise the rule.

Some traps that are easy to hit here:

- **Tests must not reach the network.** The update-check tests intercept requests and
  synthesize responses; follow that rather than talking to a real host.
- **`Bundle.main` under `swift test` is the test runner, not the app**, so it reports the
  macOS version instead of the app's. Inject the version being compared rather than reading
  the bundle.
- **Filesystem tests must pass an explicit temporary output root** and assert that output
  stays within it. Changing `HOME` alone does not redirect macOS's Documents-folder lookup;
  the transcript-store tests inject their own directory instead.
- **Match the source's actor isolation in the test class** instead of weakening the source
  annotation to make a test compile.
- **The device-switch tests are the one exception to "no hardware":** they change the real
  default output device and restore it, and skip themselves when the machine has only one
  output device. Core Audio callbacks arrive off the main actor, so collect their values in
  the lock-wrapped box in the shared test support rather than capturing a local `var` —
  Swift 6 rejects the latter, and the fix is the box, not a weaker annotation.

### Measured audio regression harness

Run `bash scripts/check-audio-regressions.sh` after capture, format conversion, input-pump,
or audio-recorder changes. The harness includes the measured AirPods duplex failure:
the physical output runs at 24,000 Hz with 480-frame callbacks every 20 ms, while the
tap and aggregate report 48,000 Hz. Tests require both the 16 kHz transcription timeline
and the decoded 48 kHz recording to preserve duration and waveform. A format assertion
alone cannot detect periodic gaps in a playable file. Stereo tests also require a signal
on either channel to reach mono transcription.

For the hardware smoke test, use AirPods as the input and output, record with its microphone
active, and verify natural playback speed and continuous sound. Start and stop another
microphone user while recording so the same output UID switches between stereo and duplex
rates. Both transcription and the saved recording must stay continuous. Switching to a
different UID alone does not cover this failure. Do not commit the test recording.

`bash scripts/check-airpods-capture.sh` runs a separate, explicit hardware timing
probe against the production capture sources. It activates the default microphone
briefly, checks analyzer duration, stops the microphone, and checks the same output
again. It saves no audio or transcript. It checks timing only: silent permission-denied
callbacks can still pass, so the audible bundle smoke test remains necessary.

### Speech-to-text fixture tests

The transcription pipeline downstream of capture — conversion, timing, the analyzer, and
language arbitration — is covered by running a real audio file through it. Synthetic input
can't tell you what text, confidence, or timings come back, so it can't catch a regression
in transcription quality.

**The audio file is not in the repository.** This project doesn't commit recorded
conversations, and the fixture is a medical consultation, so it's no exception. Point the
tests at a local file:

```bash
SCRIBIRD_STT_FIXTURE=/path/to/audio.mp3 swift test --filter SpeechTranscriptionFixtureTests
```

Without it the tests skip themselves, so CI stays green and contributors without the file
aren't blocked. If you add a fixture, record its ground-truth text and the keywords that must
survive alongside it — the tests compare against those, not against a golden transcript,
because the on-device model's exact wording changes between OS versions.

Some of these tests skip themselves with a stated reason rather than passing, to hold a known
defect visible instead of asserting the broken behavior is correct. Each skip message says
what to fix to re-enable it. **Don't loosen an assertion to turn a skip into a pass** — read
the message and either fix the defect or leave the skip alone.

### Taking screenshots for the docs

Screenshots live in `docs/images/` and are rendered from the real `TranscriptView` and
`SettingsView` with fixed English mock data. Regenerate both images with:

```bash
SCRIBIRD_UPDATE_DOC_SCREENSHOTS=1 \
  swift test --filter DocumentationScreenshotTests/test_generateEnglishReadmeScreenshots
```

The test opens actual AppKit windows so native controls and lazy transcript rows complete their
normal layout before the content views are captured at Retina resolution. Mock state injection
is compiled only in debug builds and is not reachable from the release app. Never replace these
with a real meeting capture or hand-edit transcript text into a screenshot — meeting content is
not committed in any form.

### Manual smoke test

Hardware capture, session rotation, and the global hotkey cannot be covered by `swift test`
— neither a Carbon event target nor a live capture rotation exists there. Changes to those
paths need a manual pass:

**Capture.** Build and install the bundle, start a recording, confirm both level meters move,
speak and play remote audio, then stop. Verify `transcript.jsonl`, `transcript.md`, and
`meeting.m4a` exist in `~/Documents/Scribird/<date_time>/` (or under the save location if you
changed it), and that `meeting.m4a` actually opens — a container that was never finalized still
has bytes on disk.

**Microphone mute.** While Scribird has focus and recording is active, press the configured
microphone-mute shortcut (default `⌘Y`). The microphone meter must switch to muted with no dB
value while the system meter continues moving. Change the shortcut in settings and confirm the
new combination applies immediately, then put another app in front and confirm it is not
intercepted.

**Session rotation.** While recording, start a new session, keep speaking, then stop. Two
session directories must exist, each with a playable `.m4a` and a `transcript.md` whose
timecodes start near zero. A second meeting whose timecodes carry on from where the first one
ended means the time rebase was lost. The displayed session location must switch to the new
directory at the boundary, and **no file-explorer window may open** — the boundary means the
meeting is continuing.

**Session folder.** The location must be shown in **every** state — while recording (the
session being written to), after stopping (the last one), and on a machine that has never
recorded, where it points at the root and opening it must still work even though that folder
doesn't exist yet. Then confirm stopping opens the folder by itself, turn the setting off, and
confirm stopping opens nothing while the displayed location still does. Automated tests cover
the policy but cannot see whether a real window appeared.

**Settings tabs.** Click through all three tabs. Two things to watch: the app must not die, and
no tab may clip its last row. The crash is the one that actually happened — letting the window
size itself from the content while the content sized itself from the window made switching tabs
throw an uncaught Auto Layout exception, and it leaves no crash report. The window is a fixed size
now and tabs scroll inside it, so the remaining risk is a tab that needs more height than the
window has.

**Meeting language, switched mid-recording.** Install Korean, start a recording with
`한국어 + English`, say a
sentence, then narrow it to `한국어` from the transcript window's picker. Three things must hold:
both level meters keep moving, the `.m4a` files keep growing, and — the one that actually broke —
**the sentence you said just before the switch is in `transcript.md`.** A transcriber holds an
utterance unfinalized far longer than you'd guess (measured: 13.14 s of speech stayed in one
un-finalized segment even with 1.5 s of silence between sentences), so detaching it without
draining loses everything since the last finalize, not just the current phrase. There is no way
to force a finalize while capture is open — asking for one never returns (measured: 90 s, and
10.4 s even when bounded to audio already fed), which would freeze the whole recording. Widening
(`한국어` → `한국어 + English`) has no such risk, so narrowing is the direction to test. Then
confirm the settings window's picker shows the same language as the transcript window.

**Interface language.** Switch the language in settings and confirm the transcript window
behind it redraws immediately. The strings come from a global value, so if a view forgets to
observe the language it stays in the old one until reopened — and that gap is invisible unless
you watch a second window while switching. Then record briefly, stop, and open `transcript.md`:
its speaker labels must be `Me`/`Remote` regardless of the language you picked. The file is read
later by other tools, so its vocabulary is fixed while the screen's is not.

**Save location.** Point the save location at another folder in settings, record, and confirm
the session directory is created there and the footer path matches. Then point it at a removable
volume, eject it, and start recording: the session must land in the default location **with a
notice saying why**, and settings must still list the chosen folder — the fallback keeps the
choice so re-attaching the volume returns the next session to it. Confirm the earlier sessions
stay where they were; the app never moves them. While recording, the location row must be
disabled with a stated reason. Changing it mid-session would leave one meeting's `.m4a` and
`transcript.md` in two folders, which is the failure this lock prevents and only appears with a
live capture.

**Device switching.** While recording, plug in a headset (or change the output device in
System Settings › Sound). The remote level meter must resume within about a second, a notice
must name the device it moved to, and — critically — the session must **not** split: one
session directory, one pair of `.m4a` files, and `transcript.md` timecodes that keep
increasing across the switch. Repeat for the input device with a USB microphone. Then unplug
the device mid-recording and confirm the other source keeps transcribing.

**Device pinning.** In settings, pick a specific device instead of following the system
default for one source. Then change the system default and confirm that source does **not** move while the
other one does — pinning is per-source. Change the pinned device while recording and confirm
capture reconnects without splitting the session. Finally, unplug the pinned device: the app
must fall back to the system default with a warning, and re-plugging it must return to the
pinned choice — the selection is kept, not erased.

**Global hotkey.** With **Keep transcript window on top** enabled, press the hotkey from another
frontmost app, click that app, and confirm the transcript window stays visible. Then set a combination already taken by another app and
confirm the settings footer reports the failure instead of failing silently.

**Storage failure isolation.** The audio regression harness includes an invalid owned output
parent, rotation into a healthy directory, both live engines' boundaries, and simultaneous audio
and transcript failure. It verifies playable later audio, retained transcript text and warnings,
and successful stop for an audio-only failure. Do not test this by filling a real disk.

**Window layering and close.** In Settings → General, turn **Keep transcript window on top**
off, recall the transcript, and put another app in front: that app must cover it. Relaunch and
confirm the choice remains off. Turn it on and recall the transcript to confirm it floats.
Open settings, Transcribe File, and the save folder in turn: each must appear in front of the
transcript, and the two utility windows must yield to other apps. Turning the option on while
settings is active must not cover settings; recall the transcript to restore the selected level.
Repeat during recording and confirm capture and saved output continue. Closing and reopening
Transcribe File must preserve its running job or result. Press `⌘W` in the transcript and confirm
it hides without stopping recording; the settings shortcut field must still capture `⌘W`.

**Settings.** Open the settings window with its shortcut, confirm the transcript window behind
it stays visible and recording continues, and that the rows locked for the duration of a
session are disabled with a stated reason rather than silently ignoring input.

**Update check.** Press it with the network off and confirm it reports a failure that leaves
recording unaffected. With the network on, confirm it distinguishes "up to date" from a
failure — silence for either would be indistinguishable to the user.

**Locale reservation recovery.** Fill the platform's locale-reservation quota with locales
the app doesn't use, then start a recording with two languages. It must start — the app
reclaims its own leftover reservations and retries. A failure claiming the reservation limit
was exceeded is the bug this path exists to prevent. Reservations outlive the process, so a
signed helper sharing the bundle identifier is one way to set this state up.

## Coding style

Four spaces, standard Swift API design: `UpperCamelCase` for types, `lowerCamelCase` for
properties and functions, descriptive enum cases. One primary type per file, placed in the
existing domain folder. Prefer structured concurrency and explicit actor isolation.

**Never weaken Swift 6 concurrency checking** to resolve a data-race diagnostic. Audio
callbacks run off the main actor; use the existing lock and handoff patterns.

All code comments must be written in English. Write developer-facing explanations in English.
Keep user-facing UI text
and error messages localized in Korean and English. Preserve original-language transcript
samples and quoted evidence when their exact wording matters. Comment only
non-obvious audio, timing, permission, or language-arbitration behavior — and when the reason
is an empirical finding, **record the measurement, not just the conclusion**. That convention
is why the invariants in `AGENTS.md` are recoverable at all. No formatter or linter is
configured, so match nearby code.

## Commits

This project follows [Conventional Commits v1.0.0](https://www.conventionalcommits.org/en/v1.0.0/).

```
<type>(<scope>): <subject>

[body]

[footer(s)]
```

### Type (required)

| Type | Use for | SemVer |
|---|---|---|
| `feat` | A new capability | MINOR |
| `fix` | A bug fix | PATCH |
| `refactor` | Restructuring with no behavior change | — |
| `perf` | Performance work | — |
| `test` | Tests only | — |
| `docs` | Documentation only | — |
| `chore` | Version bumps, build settings, maintenance | — |
| `style` | Formatting, no logic change | — |
| `ci` | CI/CD configuration | — |

### Scope (optional)

The scopes mirror the ADR categories, so a commit and the decision it implements name the same
area:

| Scope | Covers |
|---|---|
| `capture` | Microphone and system-audio capture, devices, levels |
| `transcription` | Analyzer sessions, language arbitration, model provisioning |
| `session` | Session boundaries, hotkeys, windows, the update check |
| `archive` | Transcript persistence and original-audio recording |

Those four are exactly the ADR categories. Two scopes exist outside that mapping because they
have no ADR to belong to:

| Scope | Covers |
|---|---|
| `plugin` | The Claude Code / Codex plugin |
| `build` | Build and install scripts, package manifest, bundle resources |

Note that a scope is a *decision* area, not a folder — `archive` covers transcript
persistence and the audio recorder even though they sit in different folders, because one ADR
governs them together. When unsure, ask which ADR the change answers to; if none does, it's
probably `plugin` or `build`.

Omit the scope when a change genuinely spans everything — a repository-wide docs pass, for
instance.

### Subject (required)

- **English**, lowercase first letter
- Imperative mood: "add", "fix", "keep" — not "added", "fixes", "keeping"
- No trailing period
- Aim for 50 characters, 72 is the hard limit

Keep subjects concise because the commit log is read through `git log`, `gh`, and GitHub's
UI, where the subject is often truncated and searched. Comments also use English;
existing Korean ADRs retain their language.

### Body (optional)

Explain **why**, not what — the diff already says what. Wrap at 72 columns.

**When a change came from a measurement, put the numbers in.** This history is the project's
primary record of hardware behavior, and there is often nowhere else that number lives. State
the value observed and the failure mode it ruled out:

```
fix(archive): raise AAC bitrate to 128k per channel

Re-transcribing 64k audio produced 배포 → 대포. 128k and lossless matched
the original exactly. Mono runs about 54 MB an hour, which is worth paying
because the whole point of keeping the original is reprocessing it.
```

### Footer (optional)

- `BREAKING CHANGE: <description>` — for changes that break compatibility (SemVer MAJOR)
- `Refs: #<issue>` — related issue
- `Co-Authored-By: Name <email>` — co-author

A breaking change is marked with `!` after the type, or with the footer:

```
feat(archive)!: move session directories under Application Support

BREAKING CHANGE: existing sessions in ~/Documents/Scribird are not migrated.
```

### Good examples

```
feat(capture): follow the system default output device while recording
fix(session): register the global hotkey from the app-launch callback
refactor(capture): share one pump between both capture paths
perf(transcription): reuse the converter across buffers of one format
test(capture): assert the tap and the monitor read the same selector
docs: restructure the README for users and add real screenshots
chore: bump the version for release
```

### Bad examples

```
# no type
Update level meter handling

# past tense, capitalized
feat: Added support for pinned devices

# too vague to be searchable
update stuff
fix bug

# two unrelated changes in one commit
feat(capture): add device pinning and fix transcript timing
```

### Atomic commits

One logical change per commit. Don't mix a fix with a feature, or a refactor with a behavior
change. When a change is large, split it — and note that this matters more here than usual:
**a commit that mixes a measurement-driven fix with unrelated work buries the measurement**,
and that record is the reason the history is worth reading.

An ADR change and the code that implements it are the exception: they belong in the *same*
commit, because a decision that isn't yet in code and code that contradicts the decision are
both worse than the pair landing together. See [ADR-first workflow](#adr-first-workflow).

## Pushing

Commit on macOS, then push from the repository's Git-only `.devcontainer`:

```bash
scripts/container-push.sh origin main      # or origin vX.Y.Z for a prepared tag
```

The script passes its arguments to `git push` inside the container for this checkout. When
no such container is running, it starts one with the pinned `@devcontainers/cli` (the first
run builds the Alpine image). It mounts `~/.ssh` read-only and needs no GitHub API
credentials; `gh` stays on the host. Run it from the primary clone: a linked worktree's Git
metadata lies outside the bind mount.

Do not try the macOS host first or use it as a fallback when the container is unavailable.
For agents, `.claude/hooks/guard-bash.py` blocks a host `git push`, `--no-verify`, `git commit
-n` and `core.hooksPath` changes. The container does not waive repository approval or security
controls. Resolve an explicit denial before retrying instead of disabling hooks or switching
environments, and push only when asked to.

## Pull requests

### Title

Same format as a commit subject:

```
feat(capture): follow the system default output device while recording
```

### Body

```markdown
## Summary

What changed, in a sentence or two.

## Motivation

Why. If a measurement drove it, the numbers go here.

## Verification

Commands you ran, and the result. Include the manual smoke test when the change
touches capture, session rotation, or the hotkey.

## Impact

Permissions, storage layout, or preference keys this affects. "None" is a valid answer.
```

Include screenshots for SwiftUI changes.

> [!IMPORTANT]
> **Never include recorded meeting audio or generated transcripts** — not in commits, not in
> issues, not in pull request attachments. This applies to screenshots too: capture a session
> you're willing to publish, not a real meeting.
