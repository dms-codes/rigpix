from __future__ import annotations

import argparse
import sqlite3
import time
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = str(BASE_DIR / "rigpix_all_catalog.db")
HOME_URL = "http://www.rigpix.com/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
}

SKIP_KEYWORDS = (
    "index.htm",
    "news",
    "link",
    "about",
    "what",
    "callbook",
    "qrz",
    "hamqth",
    "propagation",
    "aurora",
    "muf",
    "beacon",
    "repeater",
    "schematic",
    "manual",
    "abbr",
    "slang",
    "timezone",
    "silent",
    "hoax",
    "fake",
    "movie",
    "iss",
    "alpha",
)


def parse_args() -> argparse.Namespace:
    """Parse argumen baris perintah untuk menjalankan scraper katalog."""
    parser = argparse.ArgumentParser(
        description="Ambil katalog radio RigPix dan simpan ke tabel radios di SQLite."
    )
    parser.add_argument(
        "--max-brands",
        type=int,
        default=0,
        help="Batas jumlah halaman merek/kategori (0 = ambil semua).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.35,
        help="Jeda antar permintaan HTTP dalam detik.",
    )
    parser.add_argument(
        "--db",
        type=str,
        default=DB_PATH,
        help="Lokasi file database SQLite.",
    )
    return parser.parse_args()


def fetch_soup(url: str) -> BeautifulSoup:
    """Ambil konten HTML halaman dan kembalikan objek BeautifulSoup."""
    resp = requests.get(url, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    return BeautifulSoup(resp.text, "html.parser")


def clean_brand_name(raw_text: str) -> str:
    """Bersihkan teks nama merek dan hilangkan angka jumlah model di akhir bila ada."""
    text = " ".join(raw_text.split()).strip()
    parts = text.rsplit(" (", 1)
    if len(parts) == 2 and parts[1].rstrip(")").replace("+", "").strip().isdigit():
        return parts[0].strip()
    return text


def discover_brand_pages(home_url: str = HOME_URL) -> list[tuple[str, str]]:
    """Ambil daftar (brand_name, select_url) dari halaman utama RigPix."""
    soup = fetch_soup(home_url)
    base_netloc = urlparse(home_url).netloc
    brands: list[tuple[str, str]] = []
    seen_urls: set[str] = set()

    for link in soup.find_all("a", href=True):
        href = link["href"].strip()
        if not href or href.startswith("#") or href.lower().startswith("mailto:"):
            continue

        full_url = urljoin(home_url, href)
        parsed = urlparse(full_url)

        if parsed.netloc != base_netloc:
            continue
        if full_url in seen_urls or full_url.rstrip("/") == home_url.rstrip("/"):
            continue

        path_lower = parsed.path.lower()
        if not path_lower.endswith((".htm", ".html")):
            continue
        if any(skip in path_lower for skip in SKIP_KEYWORDS):
            continue

        raw_label = link.get_text(" ", strip=True)
        if len(raw_label) < 2:
            continue

        brand_name = clean_brand_name(raw_label)
        seen_urls.add(full_url)
        brands.append((brand_name, full_url))

    return brands


def extract_models_for_brand(
    soup: BeautifulSoup, brand_url: str, brand: str
) -> list[tuple[str, str, str, str]]:
    """Ekstrak (brand, section, model_name, detail_url) dari halaman suatu merek."""
    records: list[tuple[str, str, str, str]] = []
    seen_urls: set[str] = set()
    parsed_brand = urlparse(brand_url)
    brand_dir = brand_url.rsplit("/", 1)[0] + "/"

    for link in soup.find_all("a", href=True):
        href = link["href"].strip()
        model_name = " ".join(link.get_text(" ", strip=True).split())

        if not href or href.startswith("#") or href.lower().startswith("mailto:"):
            continue
        if len(model_name) < 2:
            continue

        full_url = urljoin(brand_url, href)
        parsed_target = urlparse(full_url)

        if parsed_target.netloc != parsed_brand.netloc:
            continue
        if full_url in seen_urls or full_url == brand_url:
            continue

        path_lower = parsed_target.path.lower()
        if not full_url.startswith(brand_dir) and not path_lower.endswith((".htm", ".html")):
            continue

        prev_header = link.find_previous(["h2", "h3", "h4"])
        section = (
            " ".join(prev_header.get_text(" ", strip=True).split())
            if prev_header
            else "General"
        )

        seen_urls.add(full_url)
        records.append((brand, section, model_name, full_url))

    return records


def init_db(db_path: str = DB_PATH) -> sqlite3.Connection:
    """Inisialisasi tabel radios dan indeks di SQLite."""
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS radios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            brand TEXT NOT NULL,
            section TEXT,
            model_name TEXT NOT NULL,
            detail_url TEXT NOT NULL UNIQUE
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_radios_brand ON radios(brand)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_radios_model ON radios(model_name)")
    conn.commit()
    return conn


def save_to_sqlite(
    conn: sqlite3.Connection, records: list[tuple[str, str, str, str]]
) -> None:
    """Simpan atau perbarui data model radio ke SQLite."""
    if not records:
        return
    conn.executemany(
        """
        INSERT INTO radios (brand, section, model_name, detail_url)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(detail_url) DO UPDATE SET
            brand = excluded.brand,
            section = excluded.section,
            model_name = excluded.model_name
        """,
        records,
    )
    conn.commit()


def main(
    max_brands: Optional[int] = 0,
    delay_sec: float = 0.35,
    db_path: str = DB_PATH,
) -> None:
    """Jalankan proses pengambilan katalog RigPix ke tabel radios dan cetak rekapnya."""
    conn = init_db(db_path)
    brand_pages = discover_brand_pages(HOME_URL)

    if max_brands is not None and max_brands > 0:
        brand_pages = brand_pages[:max_brands]

    print(f"Ditemukan {len(brand_pages)} halaman merek/kategori. Mulai mengambil data...")

    for idx, (brand, brand_url) in enumerate(brand_pages, start=1):
        try:
            soup = fetch_soup(brand_url)
            records = extract_models_for_brand(soup, brand_url, brand)
            save_to_sqlite(conn, records)
            print(f"[{idx}/{len(brand_pages)}] {brand}: +{len(records)} entri ({brand_url})")
        except Exception as exc:
            print(f"[{idx}/{len(brand_pages)}] {brand}: GAGAL ({exc})")

        if delay_sec > 0:
            time.sleep(delay_sec)

    total_rows = conn.execute("SELECT COUNT(*) FROM radios").fetchone()[0]
    total_brands = conn.execute("SELECT COUNT(DISTINCT brand) FROM radios").fetchone()[0]
    print(f"\nSelesai. Total entri di {db_path}: {total_rows} dari {total_brands} merek/halaman.")

    print("\n=== Rekap 15 Merek Terbanyak Entri ===")
    top_brands = conn.execute(
        """
        SELECT brand, COUNT(*) AS jumlah
        FROM radios
        GROUP BY brand
        ORDER BY jumlah DESC
        LIMIT 15
        """
    ).fetchall()
    for rank, (brand, jumlah) in enumerate(top_brands, start=1):
        print(f"{rank:2d}. {brand}: {jumlah} entri")

    conn.close()


if __name__ == "__main__":
    args = parse_args()
    limit_val = None if args.max_brands <= 0 else args.max_brands
    main(max_brands=limit_val, delay_sec=args.delay, db_path=args.db)