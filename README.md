# Piper

Piper connects Skydive and other computer-use models to tiling window managers, starting with Niri on Linux.

**Experimental source release · Linux / Wayland · MIT.** This is the desktop controller, not a speech synthesis project. It is not a turnkey installer.

## Why a controller?

A window can be visible on another monitor and still not receive a keystroke. Piper separates deciding *what* to do from deciding *where* it is safe to do it. The goal is to swap models without handing desktop control to a second application.

Consider **“Switch to Volume Control.”** Piper can resolve a supported app against Niri’s live window and workspace IDs, release the overlay’s keyboard capture, ask the compositor to focus the target, and read back the focused window. It does not repeat the switch just because verification took time. Ambiguous and unsupported actions are not a general-purpose shell.

## Read the implementation

| Path | Role |
| --- | --- |
| [Desktop panel](piper/panel.py) | Python / GTK interface, Niri window identity, workspace selection, focus checks and dispatch |
| [Command parser](piper/main.blood) | Blood grammar for constrained actions, session state, freshness and refusal behavior |
| [Local speech](piper/speech.py) | Moonshine via Swoopr voice components; final utterances, not partial transcripts |
| [Skydive adapter](piper/skydive.py) · [intent reader](skydive-intent/main.blood) | Freefall sandbox transport. Piper supplies named choices and a layout, checks the tagged reply, and retains execution control. This is not the standalone Freefall desktop bar. |
| [ModelBest](piper/provider.py) · [settings](piper/modelbest.py) · [tool parser](piper/mb_assets/piper-minicpm-offline-01/main.blood) | MiniCPM-o 5.5 realtime session, tool calls, GTK and Secret Service. See [the synthetic focus tool](piper/mb_assets/init.json) and [nested desktop check](piper/mb_assets/piper-modelbest-trial-02/one_focus.py). |

The adapters differ: local speech recognition is not the same as remote model interpretation or streamed audio. The prototype handles a small vocabulary and selected apps. It does not claim arbitrary browser control, unattended operation or support for every compositor.

## Build the offline components

Use Linux x86-64 and [Blood](https://github.com/anomalyco/blood) 0.0.22 (compiler 22a8a91f). From the repository root:

```sh
(cd piper && blood test && blood check && blood build -o permit)
(cd skydive-intent && blood test && blood check && blood build -o skydive-intent)
(cd piper/mb_assets/piper-minicpm-offline-01 && blood test && blood check && blood build -o route)
(cd piper-unified-acceptance-01 && blood test && blood check && blood build -o qa)
cp skydive-intent/skydive-intent piper/
cp piper/permit piper/skydive-intent piper/mb_assets/piper-unified-07/
sh smoke.sh
```

This tests the command path with synthetic inputs. No API key, microphone, desktop session, network call or model download is needed for the smoke check. [Verification and limitations](VERIFICATION.md).

## Desktop requirements

The local launch path is `./piper/piper --muted`. Review the source and requirements before using live controls. Voice is opt-in; use Stop to turn it off. The desktop file is a template for a launcher on PATH. It now starts muted.

- The prototype targets Niri on Wayland with a working Niri IPC socket, GTK 3, GTK Layer Shell, PyGObject, AT-SPI, systemd/logind, Linux user namespaces, a Secret Service and a PulseAudio-compatible audio service. The test apps were KDE System Settings and pavucontrol.
- The launcher expects the [Swoopr](https://github.com/shihabalratul/swoopr) Python environment at `~/.local/share/swoopr/.venv`. Local speech needs sounddevice, moonshine-voice and the Small Streaming English model layout in speech.py. No voices or weights are bundled.
- Skydive uses a separately installed, hash-pinned [Freefall](https://github.com/colonelpanic8/freefall) 0.14.0 client and RTC helper under `~/.local/opt/freefall/0.14.0`. This is an unofficial, version-sensitive transport, not an official OpenAI SDK.
- ModelBest uses websockets 17.4 and requires its own credentials. **Hosted mode is not self-contained.** The verification setup expects a separate pinned `/usr/local/bin/blood-evidence-gate` executable, not distributed here, and a nested KWin/Niri environment. The [manifest](piper/mb_assets/manifest) also pins generated files. Missing or differing dependencies can prevent the bridge from starting. Do not bypass the pins.
- Remote modes send data to their providers: model requests may include command text, available actions and workspace information. ModelBest voice mode can transmit microphone audio. Verify authorization and data handling before use. Do not share confidential screens, credentials or recordings.

## License

[MIT](LICENSE) covers the Piper code provided here. External software, account access, hosted models and model weights are not distributed or relicensed. This is an independent project, not an endorsement by the upstream projects.
