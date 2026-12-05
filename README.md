# RigPix Catalog & Specs Scraper + wxPython GUI

Alat baris perintah dan antarmuka desktop (`wxPython`) untuk mengindeks katalog perangkat radio dari RigPix ke basis data SQLite (`rigpix_all_catalog.db`), mengambil spesifikasi teknis mendalam (Level 2) dari halaman detail tiap model, serta menelusuri dan mengelola data secara lokal.

## Fitur Utama

* **Catalog Scraper (Level 1 — `main.py`):** Menemukan halaman merek/kategori dari RigPix, mengekstrak daftar model beserta `detail_url` dan bagian/kategori (`section`), lalu menyimpannya ke tabel `radios` secara *idempotent* (`ON CONFLICT(detail_url) DO UPDATE`).
* **Specs Scraper (Level 2 — `scrape_specs.py`):** Mengambil spesifikasi teknis dari tiap `detail_url` di tabel `radios` ke tabel relasional `radio_specs` (`frequency_range`, `modes`, `tx_power`, `year_released`, `summary_notes`, dan seluruh pasangan atribut dalam `specs_json`), mendukung `--skip-existing`, `--brand`, `--limit`, `--delay`, serta *retry* dan *batch commit*.
* **Desktop GUI (`rigpix_gui.py`):** Antarmuka `wxPython` dengan tabel virtual (`wx.LC_VIRTUAL`) untuk performa tinggi pada ribuan baris, panel detail spesifikasi, filter merek, **Find**, **Clear**, operasi **CRUD** (`Create`, `Read`, `Update`, `Delete`) ke SQLite, buka/salin URL, serta **sortir (`▲`/`▼`)** dan **pencarian per kolom** pada *column header*.

## Persiapan Lingkungan (`.venv`)

Disarankan menggunakan *virtual environment* mandiri di folder proyek agar dependensi tidak bercampur dengan instalasi Python sistem:

```bash
cd /Users/donnysitompul/Code/rigpix
python3 -m venv .venv
/Users/donnysitompul/Code/rigpix/.venv/bin/python -m pip install --upgrade pip
/Users/donnysitompul/Code/rigpix/.venv/bin/pip install requests beautifulsoup4 wxPython
