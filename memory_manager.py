"""Manajer memori persisten J.A.R.V.I.S. berbasis SQLite + FTS5 (stdlib saja)."""

import os
import re
import sqlite3
import threading
from datetime import datetime, timezone

DB_PATH = os.path.expanduser("~/jarvis_memory/memory.db")


def _waktu():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class MemoryManager:
    def __init__(self, db_path=DB_PATH):
        self.db_path = db_path
        folder = os.path.dirname(db_path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False, timeout=5.0)
        self._conn.row_factory = sqlite3.Row
        self._fts = True
        self._siapkan()

    def _siapkan(self):
        with self._lock, self._conn:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memori (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kategori TEXT NOT NULL,
                    kunci TEXT,
                    isi TEXT NOT NULL,
                    penting INTEGER NOT NULL DEFAULT 0,
                    dibuat TEXT NOT NULL,
                    diakses TEXT
                )
                """
            )
            self._conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_memori_kunci "
                "ON memori(kunci) WHERE kunci IS NOT NULL"
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tool_event (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    nama TEXT NOT NULL,
                    argumen TEXT,
                    hasil TEXT,
                    status TEXT,
                    dibuat TEXT NOT NULL
                )
                """
            )
            try:
                self._conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS memori_fts "
                    "USING fts5(isi, content='memori', content_rowid='id')"
                )
                self._conn.execute(
                    """
                    CREATE TRIGGER IF NOT EXISTS memori_ai AFTER INSERT ON memori BEGIN
                        INSERT INTO memori_fts(rowid, isi) VALUES (new.id, new.isi);
                    END
                    """
                )
                self._conn.execute(
                    """
                    CREATE TRIGGER IF NOT EXISTS memori_ad AFTER DELETE ON memori BEGIN
                        INSERT INTO memori_fts(memori_fts, rowid, isi)
                        VALUES ('delete', old.id, old.isi);
                    END
                    """
                )
                self._conn.execute(
                    """
                    CREATE TRIGGER IF NOT EXISTS memori_au AFTER UPDATE ON memori BEGIN
                        INSERT INTO memori_fts(memori_fts, rowid, isi)
                        VALUES ('delete', old.id, old.isi);
                        INSERT INTO memori_fts(rowid, isi) VALUES (new.id, new.isi);
                    END
                    """
                )
            except sqlite3.OperationalError:
                self._fts = False

    def simpan(self, kategori, isi, kunci=None, penting=0):
        isi = (isi or "").strip()
        if not isi:
            return 0
        sekarang = _waktu()
        with self._lock, self._conn:
            if kunci:
                baris = self._conn.execute(
                    "SELECT id FROM memori WHERE kunci = ?", (kunci,)
                ).fetchone()
                if baris is not None:
                    self._conn.execute(
                        "UPDATE memori SET kategori = ?, isi = ?, penting = ?, diakses = ? "
                        "WHERE id = ?",
                        (kategori, isi[:4000], int(penting), sekarang, baris["id"]),
                    )
                    return int(baris["id"])
            kursor = self._conn.execute(
                "INSERT INTO memori (kategori, kunci, isi, penting, dibuat, diakses) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (kategori, kunci, isi[:4000], int(penting), sekarang, sekarang),
            )
            return int(kursor.lastrowid)

    def cari(self, kueri, batas=5):
        try:
            batas = max(1, min(int(batas), 20))
        except (TypeError, ValueError):
            batas = 5
        token = re.findall(r"\w+", kueri or "")[:8]
        hasil = []
        with self._lock, self._conn:
            if self._fts and token:
                ekspresi = " OR ".join('"' + t + '"' for t in token)
                try:
                    hasil = self._conn.execute(
                        "SELECT m.id AS id, m.kategori AS kategori, m.isi AS isi "
                        "FROM memori_fts f JOIN memori m ON m.id = f.rowid "
                        "WHERE memori_fts MATCH ? ORDER BY rank LIMIT ?",
                        (ekspresi, batas),
                    ).fetchall()
                except sqlite3.OperationalError:
                    self._fts = False
                    hasil = []
            if not hasil:
                hasil = self._conn.execute(
                    "SELECT id, kategori, isi FROM memori "
                    "ORDER BY penting DESC, id DESC LIMIT ?",
                    (batas,),
                ).fetchall()
            if hasil:
                sekarang = _waktu()
                self._conn.executemany(
                    "UPDATE memori SET diakses = ? WHERE id = ?",
                    [(sekarang, int(r["id"])) for r in hasil],
                )
        return [dict(r) for r in hasil]

    def konteks(self, kueri, batas=5):
        baris = self.cari(kueri, batas)
        if not baris:
            return ""
        potong = []
        for b in baris:
            isi = re.sub(r"\s+", " ", b.get("isi", "")).strip()[:220]
            potong.append("- [" + str(b.get("kategori", "?")) + "] " + isi)
        return "[Memori jangka panjang relevan]\n" + "\n".join(potong)

    def simpan_percakapan(self, user, jawaban, jumlah_tool=0):
        isi = (
            "User: " + str(user)[:400]
            + " | Jarvis: " + str(jawaban)[:600]
            + " | alat: " + str(int(jumlah_tool))
        )
        return self.simpan("episode", isi)

    def catat_tool(self, nama, argumen, hasil, status):
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO tool_event (nama, argumen, hasil, status, dibuat) "
                "VALUES (?, ?, ?, ?, ?)",
                (str(nama)[:120], str(argumen)[:1000], str(hasil)[:1500],
                 str(status)[:40], _waktu()),
            )

    def pangkas(self, maks=2000):
        try:
            maks = max(100, int(maks))
        except (TypeError, ValueError):
            maks = 2000
        with self._lock, self._conn:
            self._conn.execute(
                "DELETE FROM memori WHERE penting = 0 AND id NOT IN "
                "(SELECT id FROM memori ORDER BY id DESC LIMIT ?)",
                (maks,),
            )
            self._conn.execute(
                "DELETE FROM tool_event WHERE id NOT IN "
                "(SELECT id FROM tool_event ORDER BY id DESC LIMIT ?)",
                (maks,),
            )

    def tutup(self):
        with self._lock:
            try:
                self._conn.commit()
            finally:
                self._conn.close()
