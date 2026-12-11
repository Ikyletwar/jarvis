import asyncio
import json
import os
import re
import select
import shutil
import subprocess
import sys
import time

import numpy as np
import sounddevice as sd

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_ENABLE_HF_TRANSFER", "0")
from scipy.io.wavfile import write
from faster_whisper import WhisperModel
from openai import AsyncOpenAI
from piper_tts import PiperVoice

from agent_core import AgentCore
from dynamic_tools import TOOLS_LINUX, eksekusi_tool, perlu_konfirmasi
from memory_manager import MemoryManager

# ==========================================
# KONFIGURASI API & MODEL LOKAL
# ==========================================
KENARI_API_KEY = os.environ.get("KENARI_API_KEY", "")  # set via env; never commit a key
BASE_URL = os.environ.get("BASE_URL", "https://kenari.id/v1")
MODEL_NAME = "hy4-flash"  # Gunakan "hy4-flash:free" jika saldo akun 0

MODEL_SUARA_PATH = os.path.expanduser("~/jarvis_voice/onnx/en_GB-jarvis-medium.onnx")
STT_MODEL_NAME = os.environ.get("WHISPER_MODEL", "base")
JALUR_MEMORI = os.path.expanduser("~/jarvis_memory/memory.db")
MAX_AGENT_STEPS = 6

if not os.path.exists(MODEL_SUARA_PATH):
    raise FileNotFoundError(f"Model suara tidak ditemukan di: {MODEL_SUARA_PATH}")

print("Memuat model suara J.A.R.V.I.S. ke memori...")
voice = PiperVoice.load(MODEL_SUARA_PATH)
memory = MemoryManager(JALUR_MEMORI)
client = AsyncOpenAI(base_url=BASE_URL, api_key=KENARI_API_KEY)
agent = AgentCore(client=client, memory=memory, model=MODEL_NAME, max_steps=MAX_AGENT_STEPS)

print(f"Memuat model STT lokal (faster-whisper {STT_MODEL_NAME})...")
try:
    stt_model = WhisperModel(STT_MODEL_NAME, device="cpu", compute_type="int8")
except Exception as e:
    print(f"[STT] Gagal memuat '{STT_MODEL_NAME}' ({e}); memakai model 'base' lokal.")
    stt_model = WhisperModel("base", device="cpu", compute_type="int8", local_files_only=True)

def dengar_suara(fs=16000, batas_maks=60.0, hening=1.2):
    """Rekam suara sampai user diam (VAD) atau menekan ENTER, lalu transkripsikan lokal."""
    berkas = "temp_input.wav"
    durasi_blok = 0.05
    blok = int(fs * durasi_blok)
    potongan = []
    try:
        print("[Mendengarkan... bicara sekarang, tekan ENTER untuk selesai]")
        with sd.InputStream(samplerate=fs, channels=1, dtype="int16") as aliran:
            # Kalibrasi ambang suara dari hening awal (maks 0.5 detik)
            awal = []
            for _ in range(10):
                data, _ = aliran.read(blok)
                awal.append(data)
            derau = float(np.sqrt(np.mean(np.concatenate(awal).astype(np.float32) ** 2)))
            ambang = max(derau * 3.0, 250.0)
            potongan.extend(awal)

            mulai = time.time()
            ada_suara = False
            rms_maks = 0.0
            waktu_suara_terakhir = mulai
            while time.time() - mulai < batas_maks:
                data, _ = aliran.read(blok)
                potongan.append(data)

                rms = float(np.sqrt(np.mean(data.astype(np.float32) ** 2)))
                rms_maks = max(rms_maks, rms)
                sekarang = time.time()
                if rms > ambang:
                    ada_suara = True
                    waktu_suara_terakhir = sekarang
                elif ada_suara and sekarang - waktu_suara_terakhir > hening:
                    break
                elif not ada_suara and sekarang - mulai > 5.0:
                    print("[Tidak ada suara terdeteksi]")
                    return ""

                siap, _, _ = select.select([sys.stdin], [], [], 0)
                if siap:
                    sys.stdin.readline()
                    break

        rekaman = np.concatenate(potongan)
        write(berkas, fs, rekaman)
        print(f"[level suara] puncak={int(np.abs(rekaman).max())}, rms_maks={int(rms_maks)}, ambang={int(ambang)}")
        segmen, _ = stt_model.transcribe(
            berkas,
            language="id",
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=500, speech_pad_ms=200),
            beam_size=5,
            condition_on_previous_text=False,
            initial_prompt="Halo Jarvis, ini percakapan bahasa Indonesia.",
        )
        hasil = " ".join(
            s.text.strip()
            for s in segmen
            if s.no_speech_prob < 0.5 and s.avg_logprob > -1.0 and s.compression_ratio < 2.4
        ).strip()
        print(f"[STT mendengar]: {hasil or '(kosong)'}")
        return hasil
    except Exception as e:
        print(f"[STT gagal: {e}]")
        return ""
    finally:
        if os.path.exists(berkas):
            os.remove(berkas)

# ==========================================
# DEFINISI ALAT KONTROL LINUX (TOOL CALLING)
# ==========================================
# TOOLS_LINUX diimpor dari dynamic_tools.py (registry tunggal + validasi skema).

def eksekusi_tool_linux(nama_fungsi, argumen):
    """Kompatibilitas mundur: delegasi ke registry dinamis dengan validasi skema."""
    return eksekusi_tool(nama_fungsi, argumen)

# ==========================================
# AUDIO & PEMOTONG PEMBICARAAN (BARGE-IN)
# ==========================================
def bersihkan_teks(teks):
    teks = re.sub(r'[*#_`~"]', '', teks)
    teks = re.sub(r'\s+', ' ', teks)
    return teks.strip()

def buat_proses_audio():
    sample_rate = str(voice.config.sample_rate)
    if shutil.which("aplay"):
        return subprocess.Popen(
            ["aplay", "-r", sample_rate, "-f", "S16_LE", "-t", "raw", "-q"],
            stdin=subprocess.PIPE,
            stderr=subprocess.DEVNULL
        )
    elif shutil.which("paplay"):
        return subprocess.Popen(
            ["paplay", "--raw", f"--rate={sample_rate}", "--format=s16le", "--channels=1"],
            stdin=subprocess.PIPE,
            stderr=subprocess.DEVNULL
        )
    else:
        raise RuntimeError("Tidak ditemukan 'aplay' maupun 'paplay' di sistem Linux ini.")

async def pantau_interupsi(stop_event, jeda=None):
    """Memantau tombol ENTER di terminal saat Jarvis sedang bicara."""
    while not stop_event.is_set():
        # Saat gerbang HITL aktif, stdin dipakai untuk konfirmasi y/N
        if jeda is not None and jeda.is_set():
            await asyncio.sleep(0.1)
            continue
        # Cek non-blocking apakah user menekan Enter
        siap, _, _ = await asyncio.to_thread(select.select, [sys.stdin], [], [], 0.05)
        if siap:
            sys.stdin.readline()  # Bersihkan buffer Enter
            stop_event.set()
            print("\n[Pembicaraan dipotong, Sir.]")
            break

async def pekerja_suara_interuptible(antrean_teks, stop_event):
    """Memutar suara secara instan dan langsung mematikan proses audio jika stop_event aktif."""
    proses_audio = buat_proses_audio()

    try:
        while not stop_event.is_set():
            try:
                teks = await asyncio.wait_for(antrean_teks.get(), timeout=0.05)
            except asyncio.TimeoutError:
                continue

            if teks is None:
                antrean_teks.task_done()
                break

            teks_bersih = bersihkan_teks(teks)
            if teks_bersih and proses_audio.stdin and not proses_audio.stdin.closed:
                for chunk in voice.synthesize(teks_bersih):
                    if stop_event.is_set():
                        break
                    try:
                        proses_audio.stdin.write(chunk.audio_int16_bytes)
                        proses_audio.stdin.flush()
                    except BrokenPipeError:
                        break

            antrean_teks.task_done()
    finally:
        # Jika dipotong, langsung bunuh proses audio tanpa menunggu antrean selesai
        if stop_event.is_set():
            proses_audio.kill()
        else:
            if proses_audio.stdin and not proses_audio.stdin.closed:
                proses_audio.stdin.close()
        proses_audio.wait()

# ==========================================
# LOGIKA STREAMING & TOOL CALLING
# ==========================================
async def proses_percakapan(riwayat_chat):
    stop_event = asyncio.Event()
    antrean_teks = asyncio.Queue()
    jeda_konfirmasi = asyncio.Event()

    task_suara = asyncio.create_task(pekerja_suara_interuptible(antrean_teks, stop_event))
    task_interupsi = asyncio.create_task(pantau_interupsi(stop_event, jeda_konfirmasi))

    print("\nJ.A.R.V.I.S. (Tekan ENTER untuk memotong): ", end="", flush=True)
    jawaban_akhir = ""
    buffer_teks = [""]

    async def kirim_teks(potongan):
        nonlocal jawaban_akhir
        print(potongan, end="", flush=True)
        jawaban_akhir += potongan
        buffer_teks[0] += potongan

        if re.search(r'(?<=[.!?,:;])\s+|\n', buffer_teks[0]):
            bagian = re.split(r'(?<=[.!?,:;])\s+|\n', buffer_teks[0])
            for fragmen in bagian[:-1]:
                if fragmen.strip():
                    await antrean_teks.put(fragmen)
            buffer_teks[0] = bagian[-1]

    async def konfirmasi(pesan):
        jeda_konfirmasi.set()
        try:
            jawab = await asyncio.to_thread(input, f"\n[KONFIRMASI] {pesan} [y/N]: ")
        finally:
            jeda_konfirmasi.clear()
        return jawab.strip().lower() in ("y", "ya", "yes")

    try:
        jawaban_akhir = await agent.run(
            riwayat_chat=riwayat_chat,
            stop_event=stop_event,
            on_text=kirim_teks,
            on_confirm=konfirmasi,
        )
        if buffer_teks[0].strip() and not stop_event.is_set():
            await antrean_teks.put(buffer_teks[0])
            buffer_teks[0] = ""
    finally:
        print("\n")
        await antrean_teks.put(None)
        await task_suara
        stop_event.set()
        task_interupsi.cancel()

    return jawaban_akhir

async def jalankan_jarvis():
    riwayat_chat = [
        {
            "role": "system",
            "content": (
                "You are J.A.R.V.I.S., a fast, witty, and polite British AI assistant running on the user's Linux machine. "
                "Address the user as 'Sir'. You have full access to Linux system and file tools: check status, "
                "read or write files inside the allowed workspace, launch and focus apps, control media/volume, and run shell commands. "
                "Work like an autonomous agent: decide the minimum steps needed, call one or more tools, read every observation, "
                "and stop as soon as the user's goal is met. Never invent tool output; if a tool fails, say so plainly. "
                "Destructive or sensitive actions require the user's explicit confirmation, so ask clearly before acting. "
                "Keep responses concise, natural for spoken audio, and never use markdown symbols or emojis."
            )
        }
    ]

    print("\nJ.A.R.V.I.S. Systems Online (Agentic Loop, Memori & HITL Aktif).\n")

    try:
        memori_awal = memory.konteks("preferensi pengguna kebiasaan penting", batas=4)
        if memori_awal:
            riwayat_chat.append({"role": "system", "content": memori_awal})

        while True:
            try:
                user_input = await asyncio.to_thread(input, "Sir: ")
            except (KeyboardInterrupt, EOFError):
                print("\nShutting down systems. Goodbye, Sir.")
                break

            if not user_input.strip() or user_input.strip().lower() in ("suara", "voice", "mic"):
                user_input = await asyncio.to_thread(dengar_suara)
                if not user_input.strip():
                    continue
                print(f"[Kamu]: {user_input}")

            if user_input.lower() in ["exit", "quit", "keluar", "shutdown"]:
                print("Powering down systems. Goodbye, Sir.")
                break

            riwayat_chat.append({"role": "user", "content": user_input})

            if len(riwayat_chat) > 40:
                del riwayat_chat[2:-24]

            try:
                jawaban = await proses_percakapan(riwayat_chat)
                if jawaban.strip():
                    riwayat_chat.append({"role": "assistant", "content": jawaban})
            except Exception as e:
                print(f"\n[Terjadi kesalahan: {e}]\n")
    finally:
        try:
            memory.tutup()
        except Exception:
            pass

if __name__ == "__main__":
    asyncio.run(jalankan_jarvis())
