from __future__ import annotations

import argparse
import json
import sqlite3
import time
from datetime import datetime, timezone
from typing import Optional

import requests
from bs4 import BeautifulSoup

DB_PATH = "rigpix_all_catalog.db"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
}


def parse_args() -> argparse.Namespace:
    """Parse argumen CLI untuk scraper spesifikasi teknis Level 2."""
    parser = argparse.ArgumentParser(
        description="Ambil seluruh data spesifikasi teknis Level 2 dari detail_url ke tabel radio_specs."
    )
    parser.add_argument(
        "--db",
        type=str,
        default=DB_PATH,
        help="Lokasi file database SQLite.",
    )
    parser.add_argument(
        "--brand",
        type=str,
        default="",
        help="Filter nama merek tertentu (pencarian sebagian, kosongkan untuk semua merek).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Batas jumlah model yang diproses per run (0 = ambil semua).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.4,
        help="Jeda antar permintaan HTTP dalam detik.",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=2,
        help="Jumlah percobaan ulang jika permintaan HTTP gagal sementara.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=25,
        help="Jumlah baris per commit ke SQLite.",
    )
    parser.add_argument(
        "--no-skip-existing",
        action="store_true",
        help="Proses ulang juga model yang sudah ada di tabel radio_specs.",
    )
    return parser.parse_args()


def init_db(conn: sqlite3.Connection) -> None:
    """Pastikan tabel radios dan radio_specs beserta indeksnya tersedia."""
    conn.execute("PRAGMA foreign_keys = ON")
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
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS radio_specs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            radio_id INTEGER NOT NULL UNIQUE,
            page_title TEXT,
            frequency_range TEXT,
            modes TEXT,
            tx_power TEXT,
            year_released TEXT,
            summary_notes TEXT,
            specs_json TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            FOREIGN KEY (radio_id) REFERENCES radios(id) ON DELETE CASCADE
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_radios_brand ON radios(brand)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_radios_model ON radios(model_name)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_radio_specs_radio_id ON radio_specs(radio_id)"
    )
    conn.commit()


def fetch_target_radios(
    conn: sqlite3.Connection,
    brand: str = "",
    limit: int = 0,
    skip_existing: bool = True,
) -> list[tuple[int, str, str, str]]:
    """Ambil daftar (id, brand, model_name, detail_url) target Level 2."""
    clauses: list[str] = ["r.detail_url IS NOT NULL", "TRIM(r.detail_url) != ''"]
    params: list[object] = []

    if brand.strip():
        clauses.append("LOWER(r.brand) LIKE LOWER(?)")
        params.append(f"%{brand.strip()}%")

    if skip_existing:
        clauses.append("s.radio_id IS NULL")

    sql = """
        SELECT r.id, r.brand, r.model_name, r.detail_url
        FROM radios r
        LEFT JOIN radio_specs s ON s.radio_id = r.id
    """
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY r.id ASC"

    if limit > 0:
        sql += " LIMIT ?"
        params.append(limit)

    return conn.execute(sql, params).fetchall()


def _clean_text(text: str) -> str:
    return " ".join(text.split()).strip()


def _match_field(specs: dict[str, str], keys: tuple[str, ...]) -> Optional[str]:
    for raw_key, raw_val in specs.items():
        k_low = raw_key.lower()
        if any(k in k_low for k in keys):
            return raw_val
    return None


def fetch_html_with_retry(
    session: requests.Session, url: str, retries: int = 2, timeout: int = 20
) -> str:
    """Ambil HTML halaman detail dengan percobaan ulang bila terjadi error jaringan/HTTP."""
    last_exc: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            resp = session.get(url, headers=HEADERS, timeout=timeout)
            resp.raise_for_status()
            if not resp.encoding or resp.encoding.lower() == "iso-8859-1":
                resp.encoding = resp.apparent_encoding or "utf-8"
            return resp.text
        except Exception as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(0.8 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


def parse_spec_page(html: str) -> dict[str, Optional[str] | str]:
    """Ekstrak pasangan spesifikasi dan kolom ringkasan dari HTML detail."""
    soup = BeautifulSoup(html, "html.parser")

    title_el = soup.find(["h1", "h2", "title"])
    page_title = _clean_text(title_el.get_text(" ", strip=True)) if title_el else ""

    specs: dict[str, str] = {}

    # 1. Pasangan label -> nilai dari baris tabel
    for row in soup.find_all("tr"):
        cells = row.find_all(["th", "td"])
        if len(cells) >= 2:
            key = _clean_text(cells[0].get_text(" ", strip=True)).rstrip(":")
            val = _clean_text(" | ".join(c.get_text(" ", strip=True) for c in cells[1:]))
            if key and val and len(key) <= 80 and key.lower() != val.lower():
                if key not in specs:
                    specs[key] = val

    # 2. Pasangan 'Label: Nilai' dari list/paragraf
    for item in soup.find_all(["li", "p"]):
        txt = _clean_text(item.get_text(" ", strip=True))
        if ":" in txt and 3 <= len(txt) <= 240:
            left, right = txt.split(":", 1)
            key = _clean_text(left)
            val = _clean_text(right)
            if key and val and len(key) <= 50 and key not in specs:
                specs[key] = val

    frequency_range = _match_field(specs, ("freq", "coverage", "band", "rx/tx"))
    modes = _match_field(specs, ("mode", "modulation", "emission"))
    tx_power = _match_field(specs, ("power", "output", "rf out", "watt"))
    year_released = _match_field(specs, ("year", "release", "date", "produced"))

    summary_parts: list[str] = []
    for p in soup.find_all("p"):
        t = _clean_text(p.get_text(" ", strip=True))
        if len(t) >= 25 and ":" not in t[:20]:
            summary_parts.append(t)
        if len(summary_parts) >= 2:
            break
    summary_notes = " / ".join(summary_parts) if summary_parts else None

    return {
        "page_title": page_title or None,
        "frequency_range": frequency_range,
        "modes": modes,
        "tx_power": tx_power,
        "year_released": year_released,
        "summary_notes": summary_notes,
        "specs_json": json.dumps(specs, ensure_ascii=False),
    }


def upsert_spec(
    conn: sqlite3.Connection,
    radio_id: int,
    parsed: dict[str, Optional[str] | str],
    commit: bool = True,
) -> None:
    """Simpan atau perbarui spesifikasi model ke tabel radio_specs."""
    fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn.execute(
        """
        INSERT INTO radio_specs (
            radio_id, page_title, frequency_range, modes, tx_power,
            year_released, summary_notes, specs_json, fetched_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(radio_id) DO UPDATE SET
            page_title = excluded.page_title,
            frequency_range = excluded.frequency_range,
            modes = excluded.modes,
            tx_power = excluded.tx_power,
            year_released = excluded.year_released,
            summary_notes = excluded.summary_notes,
            specs_json = excluded.specs_json,
            fetched_at = excluded.fetched_at
        """,
        (
            radio_id,
            parsed["page_title"],
            parsed["frequency_range"],
            parsed["modes"],
            parsed["tx_power"],
            parsed["year_released"],
            parsed["summary_notes"],
            parsed["specs_json"],
            fetched_at,
        ),
    )
    if commit:
        conn.commit()


def main() -> None:
    args = parse_args()
    skip_existing = not args.no_skip_existing

    conn = sqlite3.connect(args.db)
    init_db(conn)

    targets = fetch_target_radios(
        conn,
        brand=args.brand,
        limit=args.limit,
        skip_existing=skip_existing,
    )
    print(f"Total target Level 2 yang akan diambil: {len(targets)}")

    success_count = 0
    fail_count = 0
    pending_commits = 0

    with requests.Session() as session:
        try:
            for idx, (radio_id, brand, model_name, detail_url) in enumerate(targets, start=1):
                try:
                    html = fetch_html_with_retry(session, detail_url, retries=args.retries)
                    parsed = parse_spec_page(html)
                    pending_commits += 1
                    should_commit = pending_commits >= max(1, args.batch_size)
                    upsert_spec(conn, radio_id, parsed, commit=should_commit)
                    if should_commit:
                        pending_commits = 0

                    success_count += 1
                    print(
                        f"[{idx}/{len(targets)}] {brand} - {model_name}: OK "
                        f"(freq={parsed['frequency_range'] or '-'}, mode={parsed['modes'] or '-'})"
                    )
                except Exception as exc:
                    fail_count += 1
                    print(f"[{idx}/{len(targets)}] {brand} - {model_name}: GAGAL ({exc})")

                if args.delay > 0 and idx < len(targets):
                    time.sleep(args.delay)
        except KeyboardInterrupt:
            print("\nProses dihentikan pengguna (Ctrl+C). Menyimpan progres tersisa...")
        finally:
            conn.commit()

    total_specs = conn.execute("SELECT COUNT(*) FROM radio_specs").fetchone()[0]
    total_radios = conn.execute("SELECT COUNT(*) FROM radios").fetchone()[0]
    print(
        f"\nSelesai. Berhasil: {success_count}, Gagal: {fail_count} "
        f"(cakupan specs: {total_specs}/{total_radios} di {args.db})."
    )
    conn.close()


if __name__ == "__main__":
    main()