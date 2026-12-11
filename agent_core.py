"""Loop otonom ReAct untuk J.A.R.V.I.S.: batas langkah, retry, HITL, dan verifikasi."""

import asyncio
import json
import logging
import os
import re
from logging.handlers import RotatingFileHandler

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    RateLimitError,
)

from dynamic_tools import TOOLS_LINUX, eksekusi_tool, perlu_konfirmasi

MAX_AGENT_STEPS = 6
MAX_RETRY = 3
REQUEST_TIMEOUT = 60.0
MAX_CONTEXT_TOKENS = 6000
BATAS_TOOL = 1200
BATAS_RINGKASAN = 1000


def _siapkan_logger():
    folder = os.path.expanduser("~/jarvis_memory")
    os.makedirs(folder, exist_ok=True)
    log = logging.getLogger("jarvis.agent")
    if not log.handlers:
        log.setLevel(logging.INFO)
        handler = RotatingFileHandler(
            os.path.join(folder, "agent.log"),
            maxBytes=1_000_000,
            backupCount=2,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(handler)
        log.propagate = False
    return log


class AgentCore:
    def __init__(self, client, memory, model, max_steps=MAX_AGENT_STEPS, system_prompt=None):
        self.client = client
        self.memory = memory
        self.model = model
        self.max_steps = max(1, int(max_steps))
        self.system_prompt = system_prompt or (
            "You are J.A.R.V.I.S., a fast, witty, and polite British AI assistant "
            "running on the user's Linux machine."
        )
        self.log = _siapkan_logger()

    async def run(self, riwayat_chat, stop_event=None, on_text=None, on_confirm=None):
        berhenti = stop_event or asyncio.Event()
        pesan = self._susun_pesan(riwayat_chat)
        jawaban = ""
        catatan = []
        panggilan = {}
        langkah = 0

        while langkah < self.max_steps and not berhenti.is_set():
            langkah += 1
            self.log.info(json.dumps({
                "event": "step", "step": langkah, "max": self.max_steps,
                "messages": len(pesan),
            }))
            try:
                stream = await self._buat_stream(pesan)
            except Exception as e:
                self.log.error(json.dumps({"event": "stream_error", "step": langkah, "error": str(e)}))
                jawaban = jawaban or self._pesan_gagal()
                break

            try:
                potongan, panggilan = await self._konsumsi(stream, on_text, berhenti)
            except Exception as e:
                self.log.error(json.dumps({"event": "stream_broken", "step": langkah, "error": str(e)}))
                jawaban = jawaban or self._pesan_gagal()
                break

            jawaban += potongan
            if berhenti.is_set() or not panggilan:
                break

            pesan.append({
                "role": "assistant",
                "content": potongan or None,
                "tool_calls": self._format_tool_calls(panggilan),
            })
            for indeks in sorted(panggilan):
                hasil, status = await self._jalankan_tool(panggilan[indeks], on_confirm)
                catatan.append({"nama": panggilan[indeks]["name"], "status": status})
                pesan.append({
                    "role": "tool",
                    "tool_call_id": panggilan[indeks]["id"] or "call_" + str(indeks),
                    "content": hasil[:BATAS_TOOL],
                })
                self.log.info(json.dumps({
                    "event": "tool", "step": langkah,
                    "name": panggilan[indeks]["name"],
                    "arguments": panggilan[indeks]["arguments"][:300],
                    "status": status, "result": hasil[:300],
                }, ensure_ascii=False))
                try:
                    self.memory.catat_tool(
                        panggilan[indeks]["name"],
                        panggilan[indeks]["arguments"],
                        hasil,
                        status,
                    )
                except Exception as e:
                    self.log.warning("gagal mencatat tool_event: " + str(e))

        if langkah >= self.max_steps and panggilan and not berhenti.is_set():
            jawaban += "\n\nSaya mencapai batas langkah otonom. Perlu arahan tambahan, Sir."

        jawaban = self._verifikasi(jawaban, catatan)
        self._simpan_memori(riwayat_chat, jawaban, catatan)
        return jawaban

    async def _buat_stream(self, pesan):
        galat_terakhir = None
        for percobaan in range(1, MAX_RETRY + 1):
            try:
                return await asyncio.wait_for(
                    self.client.chat.completions.create(
                        model=self.model,
                        messages=pesan,
                        tools=TOOLS_LINUX,
                        stream=True,
                    ),
                    timeout=REQUEST_TIMEOUT,
                )
            except (APIConnectionError, APITimeoutError, RateLimitError,
                    APIStatusError, asyncio.TimeoutError) as e:
                galat_terakhir = e
                self.log.warning(json.dumps({
                    "event": "retry", "attempt": percobaan, "error": type(e).__name__,
                    "detail": str(e)[:300],
                }))
                if percobaan < MAX_RETRY:
                    await asyncio.sleep(min(2 ** (percobaan - 1), 8))
        raise galat_terakhir if galat_terakhir is not None else RuntimeError("stream gagal")

    async def _konsumsi(self, stream, on_text, berhenti):
        potongan_teks = ""
        panggilan = {}
        async for chunk in stream:
            if berhenti.is_set():
                break
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta is None:
                continue
            if delta.tool_calls:
                for tc in delta.tool_calls:
                    indeks = tc.index if tc.index is not None else 0
                    if indeks not in panggilan:
                        panggilan[indeks] = {"id": "", "name": "", "arguments": ""}
                    if tc.id:
                        panggilan[indeks]["id"] = tc.id
                    if tc.function is not None:
                        if tc.function.name:
                            panggilan[indeks]["name"] += tc.function.name
                        if tc.function.arguments:
                            panggilan[indeks]["arguments"] += tc.function.arguments
            if delta.content:
                potongan_teks += delta.content
                if on_text is not None:
                    await on_text(delta.content)
        return potongan_teks, panggilan

    def _format_tool_calls(self, panggilan):
        hasil = []
        for indeks in sorted(panggilan):
            data = panggilan[indeks]
            hasil.append({
                "id": data["id"] or "call_" + str(indeks),
                "type": "function",
                "function": {
                    "name": data["name"],
                    "arguments": data["arguments"] or "{}",
                },
            })
        return hasil

    async def _jalankan_tool(self, panggilan, on_confirm):
        nama = panggilan.get("name", "")
        mentah = panggilan.get("arguments", "") or "{}"
        try:
            argumen = json.loads(mentah)
            if not isinstance(argumen, dict):
                raise ValueError("bukan objek")
        except (json.JSONDecodeError, ValueError):
            return "Argumen tool tidak valid untuk " + str(nama) + ".", "gagal"

        perlu, alasan = perlu_konfirmasi(nama, argumen)
        if perlu:
            if on_confirm is None:
                return "Aksi dibatalkan: kanal konfirmasi tidak tersedia.", "dibatalkan"
            try:
                setuju = await on_confirm(alasan)
            except Exception as e:
                return "Aksi dibatalkan: konfirmasi gagal (" + str(e) + ").", "dibatalkan"
            if not setuju:
                return "Aksi dibatalkan oleh pengguna.", "dibatalkan"

        hasil = await asyncio.to_thread(eksekusi_tool, nama, argumen)
        hasil = str(hasil)
        status = "sukses"
        if hasil.lower().startswith(("error", "ditolak", "gagal", "tidak ada", "file tidak", "direktori tidak")):
            status = "gagal"
        return hasil, status

    def _susun_pesan(self, riwayat_chat):
        sistem = [m for m in riwayat_chat if m.get("role") == "system"]
        lain = [m for m in riwayat_chat if m.get("role") != "system"]
        if not sistem:
            sistem = [{"role": "system", "content": self.system_prompt}]
        pesan = list(sistem)

        kueri = ""
        for m in reversed(lain):
            if m.get("role") == "user" and isinstance(m.get("content"), str):
                kueri = m["content"]
                break
        if kueri:
            try:
                konteks = self.memory.konteks(kueri, batas=5)
            except Exception:
                konteks = ""
            if konteks:
                pesan.append({"role": "system", "content": konteks})

        anggaran = MAX_CONTEXT_TOKENS - self._token(pesan) - 300
        dipilih = []
        for m in reversed(lain):
            biaya = self._token([m])
            if biaya > max(anggaran, 0) and dipilih:
                break
            dipilih.append(m)
            anggaran -= biaya
        dipilih.reverse()

        terpotong = len(lain) - len(dipilih)
        if terpotong > 0:
            ringkas = self._ringkas(lain[:terpotong])
            if ringkas:
                pesan.append({"role": "system", "content": ringkas})

        pesan.extend(dipilih)
        return pesan

    def _token(self, pesan):
        total = 0
        for m in pesan:
            try:
                total += len(json.dumps(m, ensure_ascii=False))
            except (TypeError, ValueError):
                total += len(str(m))
        return total // 3

    def _ringkas(self, pesan):
        baris = []
        for m in pesan[-12:]:
            isi = m.get("content")
            if not isinstance(isi, str):
                continue
            isi = re.sub(r"\s+", " ", isi).strip()[:120]
            if isi:
                baris.append("- " + str(m.get("role", "?")) + ": " + isi)
        if not baris:
            return ""
        return ("[Ringkasan percakapan lama]\n" + "\n".join(baris))[:BATAS_RINGKASAN]

    def _pesan_gagal(self):
        return (
            "Maaf Sir, koneksi ke model sedang bermasalah, jadi saya belum bisa "
            "menyelesaikan permintaan ini. Silakan coba lagi."
        )

    def _verifikasi(self, jawaban, catatan):
        if not jawaban.strip():
            if catatan:
                return ("Saya sudah menjalankan langkah yang diminta, tetapi model "
                        "tidak mengembalikan teks jawaban.")
            return "Maaf Sir, saya belum mendapatkan jawaban dari model."
        gagal = [c for c in catatan if c.get("status") != "sukses"]
        if gagal and re.search(r"\b(berhasil|selesai|sudah|done|success)\b", jawaban, re.IGNORECASE):
            jawaban += (
                "\n\nCatatan verifikasi: ada langkah yang gagal atau dibatalkan, "
                "jadi klaim di atas belum sepenuhnya terverifikasi."
            )
        return jawaban.strip()

    def _simpan_memori(self, riwayat_chat, jawaban, catatan):
        user = ""
        for m in reversed(riwayat_chat):
            if m.get("role") == "user" and isinstance(m.get("content"), str):
                user = m["content"]
                break
        if not user or not jawaban:
            return
        try:
            self.memory.simpan_percakapan(user, jawaban, jumlah_tool=len(catatan))
            if re.search(r"\b(ingat|catat|selalu|jangan pernah|preferensiku|my preference)\b",
                         user, re.IGNORECASE):
                self.memory.simpan("preferensi", "User: " + user[:400], penting=1)
            self.memory.pangkas()
        except Exception as e:
            self.log.warning("gagal menyimpan memori: " + str(e))
