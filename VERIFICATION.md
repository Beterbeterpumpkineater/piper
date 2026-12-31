# What was verified

This is a source snapshot of the integrated desktop prototype. The included nested fixture is an earlier, separate panel used for verification. Historical development trees and unrelated applications are not a part of this repository.

- **Offline release check, Linux x86-64:** four Blood packages rebuilt in a separate directory with network isolation. 6 command, 1 Skydive intent, 2 tool routing and 2 synthetic event tests passed. The command, intent and routing executables matched the original local binary digests. Python syntax was checked on 20 source files. The six command-line smoke checks cover two focus choices, inactive voice, matching and conflicting tagged replies, and a synthetic ModelBest tool call. No inference or microphone access was needed.
- **Earlier local observations, not a fresh release test:** local voice switched between Settings and Volume Control. Skydive routing was exercised with simulated replies across two displays. A live MiniCPM request returned a focus tool call, and a nested virtual desktop confirmed a Volume Control focus change. This does not demonstrate reliable end-to-end hosted voice control.
- **Not verified:** a clean desktop install on another machine, unrestricted command coverage, other compositors, other transport versions, or live provider parity. No performance claim.

The public copy replaces machine-specific paths in launchers and fixtures, uses a generic test account label, and recalculates fixture digests. The desktop launcher template defaults to muted. No local Git history, personal account files, logs, external binaries or access keys are included. The external verifier hash is a requirement, not a bundled executable. The Python fixtures are integration research artifacts for isolated desktops, not commands to run against a personal session.

Verify source integrity with `sha256sum -c SHA256SUMS` before building. The checksum file covers tracked payloads, not itself.
