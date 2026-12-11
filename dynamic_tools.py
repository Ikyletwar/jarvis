"""Registry tool J.A.R.V.I.S., validasi skema, sandbox path, dan guardrail HITL."""

import fnmatch
import os
import shutil
import subprocess

BASE_RUMAH = os.path.expanduser("~")
WORKSPACE = os.path.realpath(os.path.expanduser("~/jarvis_workspace"))
ROOT_BACA = [
    os.path.realpath(os.path.expanduser("~/Dokumen")),
    WORKSPACE,
]
NAMA_TERLARANG = {
    ".ssh", ".gnupg", ".aws", ".kube", ".config", ".netrc", ".env",
    "id_rsa", "id_ed25519", "credentials", "credentials.json", "token",
    ".password-store", ".git-credentials",
}
BATAS_BACA = 200_000
BATAS_TULIS = 200_000
BATAS_OUTPUT = 1500
METAKARAKTER = set(";&|`$><\n\r(){}")

PERINTAH_AMAN = {
    "ls", "cat", "pwd", "whoami", "date", "uptime", "free", "df", "du",
    "ps", "uname", "nproc", "echo", "which", "find", "grep", "head", "tail",
    "wc", "xclip", "wmctrl", "xdotool", "playerctl", "pactl", "amixer",
    "notify-send", "xdg-open",
}
PERINTAH_BERISIKO = {
    "rm", "rmdir", "dd", "mkfs", "shutdown", "reboot", "poweroff", "halt",
    "sudo", "su", "kill", "pkill", "killall", "chmod", "chown", "chgrp",
    "apt", "apt-get", "dnf", "pacman", "pip", "pip3", "npm", "systemctl",
    "service", "mount", "umount", "crontab", "useradd", "passwd", "truncate",
    "mv", "cp", "ln", "chattr", "wipefs", "fdisk", "parted", "iptables",
}

TOOLS_LINUX = [
    {
        "type": "function",
        "function": {
            "name": "cek_status_sistem",
            "description": "Mengecek penggunaan CPU/load, RAM, penyimpanan disk, dan uptime sistem Linux.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "jalankan_perintah_linux",
            "description": (
                "Menjalankan perintah shell/terminal Linux atau membuka aplikasi di latar belakang. "
                "Perintah berisiko akan meminta konfirmasi pengguna lebih dulu."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "perintah": {
                        "type": "string",
                        "description": "Perintah bash Linux, misalnya 'firefox' atau 'pactl set-sink-volume @DEFAULT_SINK@ 80%'",
                    }
                },
                "required": ["perintah"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "baca_file",
            "description": "Membaca isi file teks di area izin (~/Dokumen atau ~/jarvis_workspace).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path absolut atau diawali ~"},
                    "max_baris": {"type": "integer", "description": "Jumlah baris maksimal (default 400)"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "tulis_file",
            "description": "Menulis file teks di ~/jarvis_workspace. Menimpa file lama memerlukan konfirmasi.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path tujuan di dalam ~/jarvis_workspace"},
                    "isi": {"type": "string", "description": "Isi file yang akan ditulis"},
                    "mode": {"type": "string", "enum": ["overwrite", "append"], "description": "Mode penulisan"},
                },
                "required": ["path", "isi"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "daftar_dir",
            "description": "Menampilkan isi direktori (maksimal 100 entri).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path direktori yang ingin dilihat"}
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cari_file",
            "description": "Mencari file berdasarkan pola nama (glob) di area izin, maksimal kedalaman 3.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pola": {"type": "string", "description": "Pola nama file, misalnya '*.pdf'"},
                    "root": {"type": "string", "description": "Direktori awal pencarian (default ~/Dokumen)"},
                },
                "required": ["pola"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "buka_aplikasi",
            "description": "Membuka aplikasi yang terpasang di sistem tanpa shell.",
            "parameters": {
                "type": "object",
                "properties": {
                    "nama_aplikasi": {"type": "string", "description": "Nama executable, misalnya 'firefox'"}
                },
                "required": ["nama_aplikasi"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fokus_jendela",
            "description": "Memfokuskan jendela aplikasi berdasarkan potongan judul.",
            "parameters": {
                "type": "object",
                "properties": {
                    "judul": {"type": "string", "description": "Potongan judul jendela"}
                },
                "required": ["judul"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ambil_clipboard",
            "description": "Membaca teks clipboard (X11) atau teks yang sedang diblok.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "tulis_clipboard",
            "description": "Menyalin teks ke clipboard X11.",
            "parameters": {
                "type": "object",
                "properties": {
                    "teks": {"type": "string", "description": "Teks yang akan disalin"}
                },
                "required": ["teks"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kontrol_media",
            "description": "Mengontrol pemutar media atau volume sistem.",
            "parameters": {
                "type": "object",
                "properties": {
                    "aksi": {
                        "type": "string",
                        "enum": [
                            "play_pause", "next", "previous", "stop",
                            "volume_up", "volume_down", "mute",
                        ],
                        "description": "Aksi kontrol media/volume",
                    }
                },
                "required": ["aksi"],
            },
        },
    },
]

_SKEMA = {t["function"]["name"]: t["function"]["parameters"] for t in TOOLS_LINUX}


def validasi_argumen(nama, argumen):
    skema = _SKEMA.get(nama)
    if skema is None:
        return False, "Tool tidak dikenal: " + str(nama)
    if argumen is None:
        argumen = {}
    if not isinstance(argumen, dict):
        return False, "Argumen harus berupa objek JSON"
    for wajib in skema.get("required", []):
        if wajib not in argumen:
            return False, "Argumen wajib hilang: " + str(wajib)
    properti = skema.get("properties", {})
    for kunci, nilai in argumen.items():
        aturan = properti.get(kunci)
        if aturan is None:
            return False, "Argumen tidak dikenal: " + str(kunci)
        tipe = aturan.get("type")
        if tipe == "string" and not isinstance(nilai, str):
            return False, "Argumen " + kunci + " harus string"
        if tipe == "integer":
            if isinstance(nilai, bool) or not isinstance(nilai, int):
                return False, "Argumen " + kunci + " harus integer"
        if tipe == "boolean" and not isinstance(nilai, bool):
            return False, "Argumen " + kunci + " harus boolean"
        pilihan = aturan.get("enum")
        if pilihan and nilai not in pilihan:
            return False, "Nilai " + kunci + " harus salah satu dari: " + str(pilihan)
    return True, ""


def _dalam_root(path, root):
    try:
        return os.path.commonpath([root, path]) == root
    except ValueError:
        return False


def _validasi_path(path, untuk_tulis=False):
    if not isinstance(path, str) or not path.strip():
        return None, "Path kosong"
    kandidat = os.path.realpath(os.path.expanduser(path.strip()))
    if untuk_tulis:
        if not _dalam_root(kandidat, WORKSPACE):
            return None, "Akses ditolak: penulisan hanya diizinkan di ~/jarvis_workspace"
    else:
        if not any(_dalam_root(kandidat, root) for root in ROOT_BACA):
            return None, "Akses ditolak: path di luar ~/Dokumen dan ~/jarvis_workspace"
    bagian = [b.lower() for b in kandidat.split(os.sep) if b]
    for b in bagian:
        if b in NAMA_TERLARANG:
            return None, "Akses ditolak: path sensitif (" + b + ")"
    return kandidat, ""


def _perintah_aman(perintah):
    if not isinstance(perintah, str):
        return False
    perintah = perintah.strip()
    if not perintah or len(perintah) > 300:
        return False
    if any(k in perintah for k in METAKARAKTER):
        return False
    for sensitif in (".ssh", ".gnupg", ".aws", ".env", "id_rsa", "id_ed25519", "/etc/shadow"):
        if sensitif in perintah:
            return False
    bagian = perintah.split()
    if not bagian:
        return False
    pertama = os.path.basename(bagian[0])
    if pertama in PERINTAH_BERISIKO:
        return False
    if pertama not in PERINTAH_AMAN:
        return False
    if pertama == "find" and any(b in perintah for b in ("-delete", "-exec", "-execdir")):
        return False
    if pertama in ("xdotool", "wmctrl") and any(b in perintah for b in ("kill", "close")):
        return False
    return True


def perlu_konfirmasi(nama, argumen):
    if nama in (
        "cek_status_sistem", "baca_file", "daftar_dir", "cari_file",
        "ambil_clipboard", "kontrol_media", "buka_aplikasi", "fokus_jendela",
    ):
        return False, ""
    if nama == "tulis_clipboard":
        return False, ""
    if nama == "tulis_file":
        path = argumen.get("path", "") if isinstance(argumen, dict) else ""
        if isinstance(path, str) and path.strip():
            sasaran = os.path.realpath(os.path.expanduser(path.strip()))
            if os.path.exists(sasaran):
                return True, "Menimpa file yang sudah ada: " + sasaran
        return False, ""
    if nama == "jalankan_perintah_linux":
        perintah = argumen.get("perintah", "") if isinstance(argumen, dict) else ""
        if _perintah_aman(perintah):
            return False, ""
        return True, "Perintah berisiko: " + str(perintah)[:160]
    return True, "Tool tidak dikenal memerlukan konfirmasi: " + str(nama)


def _status_sistem():
    hasil = []
    try:
        uptime = subprocess.check_output(["uptime", "-p"], text=True, timeout=5).strip()
        hasil.append("Uptime: " + uptime)
    except Exception:
        hasil.append("Uptime: tidak tersedia")
    try:
        muat = os.getloadavg()
        hasil.append("Load: " + format(muat[0], ".2f"))
    except OSError:
        pass
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            info = f.read()
        total = 0
        tersedia = 0
        for baris in info.splitlines():
            if baris.startswith("MemTotal:"):
                total = int(baris.split()[1])
            elif baris.startswith("MemAvailable:"):
                tersedia = int(baris.split()[1])
        if total:
            terpakai = (total - tersedia) / (1024 * 1024)
            hasil.append("RAM used: " + format(terpakai, ".1f") + " GiB / "
                         + format(total / (1024 * 1024), ".1f") + " GiB")
    except Exception:
        pass
    try:
        disk = shutil.disk_usage("/")
        hasil.append(
            "Root Disk: " + format(disk.used / (1024 ** 3), ".1f") + " GiB / "
            + format(disk.total / (1024 ** 3), ".1f") + " GiB ("
            + format(100.0 * disk.used / disk.total, ".1f") + "%)"
        )
    except Exception:
        pass
    return ", ".join(hasil) if hasil else "Status sistem tidak tersedia."


def _jalankan_shell(perintah):
    try:
        hasil = subprocess.run(
            perintah, shell=True, text=True, capture_output=True,
            timeout=10, start_new_session=True,
        )
        keluaran = (hasil.stdout or "").strip() or (hasil.stderr or "").strip()
        if not keluaran:
            keluaran = "Perintah selesai tanpa output (kode " + str(hasil.returncode) + ")."
        return keluaran[:BATAS_OUTPUT]
    except subprocess.TimeoutExpired:
        return "Aplikasi atau proses latar belakang berhasil dijalankan."
    except Exception as e:
        return "Error eksekusi: " + str(e)


def _baca_file(path, max_baris=400):
    sasaran, galat = _validasi_path(path)
    if galat:
        return galat
    if not os.path.isfile(sasaran):
        return "File tidak ditemukan: " + sasaran
    try:
        if os.path.getsize(sasaran) > BATAS_BACA:
            return "File terlalu besar (maks 200 KB)."
        with open(sasaran, "r", encoding="utf-8", errors="replace") as f:
            baris = f.readlines()
    except Exception as e:
        return "Gagal membaca file: " + str(e)
    try:
        batas = max(1, min(int(max_baris), 2000))
    except (TypeError, ValueError):
        batas = 400
    teks = "".join(baris[:batas])
    if len(baris) > batas:
        teks += "\n... (" + str(len(baris) - batas) + " baris lagi)"
    return teks[:BATAS_OUTPUT * 2]


def _tulis_file(path, isi, mode="overwrite"):
    sasaran, galat = _validasi_path(path, untuk_tulis=True)
    if galat:
        return galat
    if not isinstance(isi, str):
        return "Isi file harus string."
    if len(isi) > BATAS_TULIS:
        return "Isi terlalu besar (maks 200 KB)."
    try:
        folder = os.path.dirname(sasaran)
        if folder:
            os.makedirs(folder, exist_ok=True)
        with open(sasaran, "a" if mode == "append" else "w", encoding="utf-8") as f:
            f.write(isi)
    except Exception as e:
        return "Gagal menulis file: " + str(e)
    return "File tersimpan: " + sasaran + " (" + str(len(isi)) + " karakter, mode " + mode + ")."


def _daftar_dir(path):
    sasaran, galat = _validasi_path(path)
    if galat:
        return galat
    if not os.path.isdir(sasaran):
        return "Direktori tidak ditemukan: " + sasaran
    try:
        entri = list(os.scandir(sasaran))
        entri.sort(key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()))
    except Exception as e:
        return "Gagal membaca direktori: " + str(e)
    baris = []
    for e in entri[:100]:
        try:
            tanda = "/" if e.is_dir(follow_symlinks=False) else ""
            ukuran = "" if tanda else " (" + str(e.stat(follow_symlinks=False).st_size) + " B)"
        except OSError:
            tanda = ""
            ukuran = ""
        baris.append(e.name + tanda + ukuran)
    sisa = len(entri) - len(baris)
    if sisa > 0:
        baris.append("... (" + str(sisa) + " entri lagi)")
    return "\n".join(baris) if baris else "(direktori kosong)"


def _cari_file(pola, root=None):
    if not isinstance(pola, str) or not pola.strip():
        return "Pola pencarian kosong."
    awal, galat = _validasi_path(root or os.path.expanduser("~/Dokumen"))
    if galat:
        return galat
    if not os.path.isdir(awal):
        return "Direktori awal tidak ditemukan: " + awal
    hasil = []
    dilewati = {"node_modules", ".git", "__pycache__", ".cache", "venv", ".venv"}
    for akar, folder, file in os.walk(awal):
        kedalaman = akar[len(awal):].count(os.sep)
        if kedalaman >= 3:
            folder[:] = []
        folder[:] = [f for f in folder if not f.startswith(".") and f not in dilewati]
        for nama in file:
            if fnmatch.fnmatch(nama, pola):
                hasil.append(os.path.join(akar, nama))
                if len(hasil) >= 50:
                    break
        if len(hasil) >= 50:
            break
    if not hasil:
        return "Tidak ada file yang cocok dengan pola " + pola
    return "\n".join(hasil)


def _buka_aplikasi(nama_aplikasi):
    nama = (nama_aplikasi or "").strip()
    if not nama or any(c in nama for c in METAKARAKTER) or "/" in nama:
        return "Nama aplikasi tidak valid."
    jalur = shutil.which(nama)
    if not jalur:
        return "Aplikasi tidak ditemukan: " + nama
    try:
        subprocess.Popen(
            [jalur], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL, start_new_session=True,
        )
    except Exception as e:
        return "Gagal menjalankan aplikasi: " + str(e)
    return "Aplikasi dijalankan: " + nama


def _fokus_jendela(judul):
    judul = (judul or "").strip()
    if not judul:
        return "Judul jendela kosong."
    try:
        if shutil.which("wmctrl"):
            subprocess.run(["wmctrl", "-a", judul], timeout=5, check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return "Jendela difokuskan: " + judul
        if shutil.which("xdotool"):
            keluaran = subprocess.check_output(
                ["xdotool", "search", "--name", judul], text=True, timeout=5
            ).split()
            if not keluaran:
                return "Jendela tidak ditemukan: " + judul
            subprocess.run(
                ["xdotool", "windowactivate", keluaran[0]], timeout=5, check=False,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            return "Jendela difokuskan: " + judul
    except Exception as e:
        return "Gagal memfokuskan jendela: " + str(e)
    return "wmctrl/xdotool tidak tersedia."


def _ambil_clipboard():
    for seleksi in ("clipboard", "primary"):
        if not shutil.which("xclip"):
            return "xclip tidak tersedia."
        try:
            keluaran = subprocess.check_output(
                ["xclip", "-o", "-selection", seleksi], text=True, timeout=5, stderr=subprocess.DEVNULL
            )
            if keluaran.strip():
                return keluaran[:BATAS_OUTPUT]
        except Exception:
            continue
    return "Clipboard kosong."


def _tulis_clipboard(teks):
    if not shutil.which("xclip"):
        return "xclip tidak tersedia."
    try:
        subprocess.run(
            ["xclip", "-i", "-selection", "clipboard"], input=teks, text=True,
            timeout=5, check=False,
        )
    except Exception as e:
        return "Gagal menyalin ke clipboard: " + str(e)
    return "Teks disalin ke clipboard (" + str(len(teks)) + " karakter)."


def _kontrol_media(aksi):
    if aksi in ("volume_up", "volume_down", "mute"):
        if not shutil.which("pactl"):
            return "pactl tidak tersedia."
        if aksi == "volume_up":
            perintah = ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "+5%"]
        elif aksi == "volume_down":
            perintah = ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-5%"]
        else:
            perintah = ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"]
    else:
        if not shutil.which("playerctl"):
            return "playerctl tidak tersedia."
        peta = {
            "play_pause": ["playerctl", "play-pause"],
            "next": ["playerctl", "next"],
            "previous": ["playerctl", "previous"],
            "stop": ["playerctl", "stop"],
        }
        perintah = peta.get(aksi)
        if perintah is None:
            return "Aksi media tidak dikenal."
    try:
        subprocess.run(perintah, timeout=5, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        return "Gagal mengontrol media: " + str(e)
    return "Aksi dijalankan: " + aksi


def eksekusi_tool(nama, argumen):
    sah, pesan = validasi_argumen(nama, argumen)
    if not sah:
        return "Ditolak: " + pesan
    argumen = argumen or {}
    try:
        if nama == "cek_status_sistem":
            return _status_sistem()
        if nama == "jalankan_perintah_linux":
            return _jalankan_shell(argumen.get("perintah", ""))
        if nama == "baca_file":
            return _baca_file(argumen.get("path", ""), argumen.get("max_baris", 400))
        if nama == "tulis_file":
            return _tulis_file(
                argumen.get("path", ""),
                argumen.get("isi", ""),
                argumen.get("mode", "overwrite"),
            )
        if nama == "daftar_dir":
            return _daftar_dir(argumen.get("path", ""))
        if nama == "cari_file":
            return _cari_file(argumen.get("pola", ""), argumen.get("root"))
        if nama == "buka_aplikasi":
            return _buka_aplikasi(argumen.get("nama_aplikasi", ""))
        if nama == "fokus_jendela":
            return _fokus_jendela(argumen.get("judul", ""))
        if nama == "ambil_clipboard":
            return _ambil_clipboard()
        if nama == "tulis_clipboard":
            return _tulis_clipboard(argumen.get("teks", ""))
        if nama == "kontrol_media":
            return _kontrol_media(argumen.get("aksi", ""))
    except Exception as e:
        return "Error tool " + str(nama) + ": " + str(e)
    return "Fungsi tidak dikenali."
