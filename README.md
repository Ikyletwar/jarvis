# J.A.R.V.I.S.

A voice assistant that actually runs your Linux box. Local speech in, local speech out, a tool-calling agent loop in the middle, and a spoken reply you can talk over.

No cloud STT, no cloud TTS. Whisper runs on CPU through `faster-whisper`, the voice is a Piper ONNX model, and the only network call is to the chat model you configure. It listens until you stop talking, transcribes, decides what tools to call, executes them, and speaks the answer — while staying interruptible the whole time.

```
Sir: ▸ (press ENTER on an empty line to speak)
[mendengarkan...]  → faster-whisper → text
agent loop          → tool calls → shell / files / apps / media
streamed reply      → piper → aplay, chunk by chunk, cancellable
```

## What it does

- **Voice in / voice out, both local.** `faster-whisper` (default `base`, override with `WHISPER_MODEL`) with VAD-based endpointing, and Piper synthesis streamed straight into `aplay` or `paplay`.
- **Interruptible speech.** Press ENTER mid-sentence and the audio pipe is killed immediately — not after the sentence finishes.
- **Agentic tool loop.** Up to six steps per turn; every observation is fed back to the model, which stops when the goal is met instead of narrating.
- **Human-in-the-loop confirmation.** Destructive or sensitive actions pause the agent and block on a `y/N` prompt in the terminal. Overlay flags stop the ENTER key from being swallowed while that prompt is open.
- **Persistent memory.** Conversations and extracted facts land in SQLite (`~/jarvis_memory/memory.db`) with FTS search; relevant context is injected at the start of each session.
- **Context budget.** History is compacted against a 6 000-token ceiling so long sessions don't blow the window.
- **Typed fallback.** Type instead of talking; `exit`, `quit`, `keluar`, `shutdown` end the session.

## Tools

`dynamic_tools.py` is a single registry with JSON schemas and argument validation:

| Tool | Purpose |
| --- | --- |
| `cek_status_sistem` | CPU, memory, disk, uptime |
| `jalankan_perintah_linux` | Shell command with timeout and output capture |
| `baca_file` / `tulis_file` | Read and write files inside the workspace |
| `daftar_dir` / `cari_file` | Directory listing, recursive find |
| `buka_aplikasi` / `fokus_jendela` | Launch and focus desktop applications |
| `ambil_clipboard` / `tulis_clipboard` | Clipboard read and write |
| `kontrol_media` | Play/pause, next/previous, volume |

Sensitive paths (`id_rsa`, `id_ed25519`, `.git-credentials`, password stores) are filtered, and anything destructive routes through the confirmation gate before execution.

## Requirements

- Linux with `aplay` (alsa-utils) or `paplay` (pulseaudio-utils)
- Python 3.10+
- A Piper voice model at `~/jarvis_voice/onnx/en_GB-jarvis-medium.onnx` (+ `.json`)
- An OpenAI-compatible chat endpoint

```bash
pip install -r requirements.txt
```

## Setup

```bash
cp .env.example .env
# put your key in the environment, not in the source
export KENARI_API_KEY="..."
export BASE_URL="https://kenari.id/v1"      # any OpenAI-compatible base URL
```

Credentials are read from the environment only. Nothing is hard-coded.

### Voice model

```bash
mkdir -p ~/jarvis_voice/onnx
# en_GB-jarvis-medium.onnx and en_GB-jarvis-medium.onnx.json from the Piper voices set
```

The app refuses to start if the model is missing rather than falling back to silence.

## Run

```bash
python3 jarvis.py
```

| Input | Behaviour |
| --- | --- |
| empty line / `suara` / `voice` / `mic` | record from the microphone |
| any text | send it as a typed prompt |
| `exit` `quit` `keluar` `shutdown` | power down |
| ENTER while it speaks | cut the speech immediately |
| `y` / `n` at `[KONFIRMASI]` | approve or refuse a dangerous tool call |

## Files

```
jarvis.py          entry point: audio capture, STT, TTS pipeline, interrupt handling, REPL
agent_core.py      agent loop: streaming, tool-call parsing, context trimming, memory writes
dynamic_tools.py   tool registry: schemas, validation, execution, sensitive-path filter
memory_manager.py  SQLite store with FTS search and conversation logging
```

## Notes

Endpointing is RMS-based with a calibrated noise floor: it samples half a second of silence first, sets the threshold at three times that, and stops after 1.2 s of quiet or 60 s total. Transcription drops segments with high `no_speech_prob`, low average logprob, or suspicious compression ratios, which kills most hallucinated text on silence.

Model temperature and endpoint are configuration, not architecture — point `BASE_URL` at anything that speaks the OpenAI chat API.

## License

MIT.
