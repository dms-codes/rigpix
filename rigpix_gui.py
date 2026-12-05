from __future__ import annotations

import json
import os
import sqlite3
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import wx

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = str(BASE_DIR / "rigpix_all_catalog.db")


class RadioRecordDialog(wx.Dialog):
    """Dialog form untuk Create dan Update data radio serta spesifikasi Level 2."""

    def __init__(
        self,
        parent: wx.Window,
        title: str,
        initial_data: Optional[dict[str, str]] = None,
    ) -> None:
        super().__init__(
            parent,
            title=title,
            size=(540, 520),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        data = initial_data or {}

        panel = wx.Panel(self)
        root_sizer = wx.BoxSizer(wx.VERTICAL)
        grid = wx.FlexGridSizer(rows=9, cols=2, vgap=10, hgap=12)
        grid.AddGrowableCol(1, proportion=1)

        def add_field(label_text: str, value: str, multiline: bool = False) -> wx.TextCtrl:
            lbl = wx.StaticText(panel, label=label_text)
            if label_text.endswith("*"):
                lbl.SetFont(lbl.GetFont().Bold())
            style = wx.TE_MULTILINE if multiline else 0
            size = (-1, 70) if multiline else (-1, -1)
            ctrl = wx.TextCtrl(panel, value=value, style=style, size=size)
            grid.Add(
                lbl,
                flag=wx.ALIGN_CENTER_VERTICAL if not multiline else wx.ALIGN_TOP | wx.TOP,
                border=4,
            )
            grid.Add(ctrl, flag=wx.EXPAND)
            return ctrl

        self.brand_ctrl = add_field("Merek *", data.get("brand", ""))
        self.model_ctrl = add_field("Model *", data.get("model_name", ""))
        self.section_ctrl = add_field("Section / Kategori", data.get("section", "General"))
        self.url_ctrl = add_field("Detail URL *", data.get("detail_url", ""))
        self.freq_ctrl = add_field("Rentang Frekuensi", data.get("frequency_range", ""))
        self.modes_ctrl = add_field("Mode", data.get("modes", ""))
        self.power_ctrl = add_field("Daya TX", data.get("tx_power", ""))
        self.year_ctrl = add_field("Tahun Rilis", data.get("year_released", ""))
        self.notes_ctrl = add_field(
            "Catatan / Ringkasan", data.get("summary_notes", ""), multiline=True
        )

        root_sizer.Add(grid, proportion=1, flag=wx.ALL | wx.EXPAND, border=16)

        btn_sizer = wx.StdDialogButtonSizer()
        btn_ok = wx.Button(panel, wx.ID_OK, label="Simpan")
        btn_cancel = wx.Button(panel, wx.ID_CANCEL, label="Batal")
        btn_ok.SetDefault()
        btn_sizer.AddButton(btn_ok)
        btn_sizer.AddButton(btn_cancel)
        btn_sizer.Realize()

        root_sizer.Add(btn_sizer, flag=wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, border=16)
        panel.SetSizer(root_sizer)
        self.Layout()
        self.CentreOnParent()

        btn_ok.Bind(wx.EVT_BUTTON, self._on_submit)

    def _on_submit(self, _event: wx.CommandEvent) -> None:
        if not self.brand_ctrl.GetValue().strip():
            wx.MessageBox("Kolom 'Merek' wajib diisi.", "Validasi", wx.OK | wx.ICON_WARNING, self)
            self.brand_ctrl.SetFocus()
            return
        if not self.model_ctrl.GetValue().strip():
            wx.MessageBox("Kolom 'Model' wajib diisi.", "Validasi", wx.OK | wx.ICON_WARNING, self)
            self.model_ctrl.SetFocus()
            return
        if not self.url_ctrl.GetValue().strip():
            wx.MessageBox("Kolom 'Detail URL' wajib diisi.", "Validasi", wx.OK | wx.ICON_WARNING, self)
            self.url_ctrl.SetFocus()
            return
        self.EndModal(wx.ID_OK)

    def get_values(self) -> dict[str, str]:
        return {
            "brand": self.brand_ctrl.GetValue().strip(),
            "model_name": self.model_ctrl.GetValue().strip(),
            "section": self.section_ctrl.GetValue().strip() or "General",
            "detail_url": self.url_ctrl.GetValue().strip(),
            "frequency_range": self.freq_ctrl.GetValue().strip(),
            "modes": self.modes_ctrl.GetValue().strip(),
            "tx_power": self.power_ctrl.GetValue().strip(),
            "year_released": self.year_ctrl.GetValue().strip(),
            "summary_notes": self.notes_ctrl.GetValue().strip(),
        }


class VirtualRigPixList(wx.ListCtrl):
    """Tabel virtual berkinerja tinggi dengan header kolom sortable dan searchable."""

    # (col_index, label, width, db_key, sort_type)
    COLUMNS: list[tuple[int, str, int, str, str]] = [
        (0, "ID", 65, "id", "int"),
        (1, "Merek", 180, "brand", "str"),
        (2, "Model", 220, "model_name", "str"),
        (3, "Frekuensi", 165, "frequency_range", "str"),
        (4, "Mode", 125, "modes", "str"),
        (5, "Daya TX", 110, "tx_power", "str"),
        (6, "Detail URL", 260, "detail_url", "str"),
    ]

    def __init__(self, parent: wx.Window) -> None:
        super().__init__(
            parent,
            style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_SINGLE_SEL | wx.BORDER_SIMPLE,
        )
        self.rows: list[dict[str, Any]] = []
        self.sort_col: int = 0
        self.sort_asc: bool = True
        self.col_filters: dict[int, str] = {}

        for idx, (_c, title, width, _key, _stype) in enumerate(self.COLUMNS):
            self.InsertColumn(idx, title, width=width)
        self.update_headers()

    def base_label(self, col_idx: int) -> str:
        return self.COLUMNS[col_idx][1]

    def db_key_for_col(self, col_idx: int) -> str:
        return self.COLUMNS[col_idx][3]

    def sort_type_for_col(self, col_idx: int) -> str:
        return self.COLUMNS[col_idx][4]

    def update_headers(self) -> None:
        for idx, (_c, title, _w, _key, _stype) in enumerate(self.COLUMNS):
            label = title
            flt = self.col_filters.get(idx, "").strip()
            if flt:
                label = f"{label} [?={flt}]"
            if idx == self.sort_col:
                arrow = "▲" if self.sort_asc else "▼"
                label = f"{label} {arrow}"
            col_item = self.GetColumn(idx)
            col_item.SetText(label)
            self.SetColumn(idx, col_item)

    def apply_sort_and_refresh(self) -> None:
        key = self.db_key_for_col(self.sort_col)
        stype = self.sort_type_for_col(self.sort_col)

        def sort_key(rec: dict[str, Any]) -> Any:
            val = rec.get(key)
            if stype == "int":
                try:
                    return (0, int(val))
                except (TypeError, ValueError):
                    return (1, 0)
            text = "" if val is None else str(val).strip().lower()
            is_empty = 1 if text in ("", "-") else 0
            return (is_empty, text)

        self.rows.sort(key=sort_key, reverse=not self.sort_asc)
        self.update_headers()
        self.SetItemCount(len(self.rows))
        if self.rows:
            self.RefreshItems(0, len(self.rows) - 1)
        self.Refresh()

    def set_rows(self, rows: list[dict[str, Any]]) -> None:
        self.rows = list(rows)
        self.apply_sort_and_refresh()

    def get_cell_text(self, row: dict[str, Any], col: int) -> str:
        key = self.db_key_for_col(col)
        val = row.get(key)
        if col == 0:
            return "" if val is None else str(val)
        if col in (3, 4, 5):
            return "-" if not val else str(val)
        return "" if val is None else str(val)

    def OnGetItemText(self, item: int, column: int) -> str:
        if item < 0 or item >= len(self.rows):
            return ""
        return self.get_cell_text(self.rows[item], column)


class RigPixMacFrame(wx.Frame):
    """Jendela bergaya macOS untuk Find, Clear, CRUD, serta Sort & Search per Kolom."""

    def __init__(self, db_path: str = DB_PATH) -> None:
        super().__init__(
            None,
            title="RigPix Catalog & Specs",
            size=(1180, 720),
        )
        self.SetMinSize((920, 560))
        self.db_path = db_path
        self.current_rows: list[dict[str, Any]] = []

        self._init_schema_if_needed()
        self._build_ui()
        self._reload_brands(keep_selection=False)
        self._run_find()
        self.Layout()
        self.Centre()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_schema_if_needed(self) -> None:
        os.makedirs(os.path.dirname(self.db_path) or ".", exist_ok=True)
        conn = self._connect()
        try:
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
        finally:
            conn.close()

    def _build_ui(self) -> None:
        is_dark = wx.SystemSettings.GetAppearance().IsDark()
        bg_color = wx.Colour(28, 28, 30) if is_dark else wx.Colour(245, 245, 247)
        card_color = wx.Colour(44, 44, 46) if is_dark else wx.Colour(255, 255, 255)

        panel = wx.Panel(self)
        panel.SetBackgroundColour(bg_color)

        root = wx.BoxSizer(wx.VERTICAL)

        # Baris 1: Filter Merek, Pencarian Global (Find), dan Clear
        find_card = wx.Panel(panel)
        find_card.SetBackgroundColour(card_color)
        find_sizer = wx.BoxSizer(wx.HORIZONTAL)

        lbl_brand = wx.StaticText(find_card, label="Merek")
        self.brand_choice = wx.Choice(find_card, choices=["Semua Merek"], size=(210, -1))
        self.brand_choice.SetSelection(0)

        self.search_ctrl = wx.TextCtrl(
            find_card,
            value="",
            style=wx.TE_PROCESS_ENTER,
            size=(260, -1),
        )
        self.search_ctrl.SetHint("Find model, frekuensi, mode, daya...")

        self.btn_find = wx.Button(find_card, label="Find")
        self.btn_clear = wx.Button(find_card, label="Clear")

        find_sizer.Add(lbl_brand, flag=wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, border=6)
        find_sizer.Add(self.brand_choice, flag=wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, border=12)
        find_sizer.Add(
            self.search_ctrl,
            proportion=1,
            flag=wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
            border=8,
        )
        find_sizer.Add(self.btn_find, flag=wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, border=6)
        find_sizer.Add(self.btn_clear, flag=wx.ALIGN_CENTER_VERTICAL)
        find_card.SetSizer(find_sizer)

        root.Add(find_card, flag=wx.LEFT | wx.RIGHT | wx.TOP | wx.EXPAND, border=12)

        # Baris 2: Aksi CRUD, Utilitas URL, & Hint Column Header
        crud_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_create = wx.Button(panel, label="+ Tambah")
        self.btn_update = wx.Button(panel, label="Edit")
        self.btn_delete = wx.Button(panel, label="Hapus")
        self.btn_open_url = wx.Button(panel, label="Buka URL")
        self.btn_copy_url = wx.Button(panel, label="Salin URL")

        hint_col = wx.StaticText(
            panel,
            label="Klik header kolom: Sort · Klik kanan header: Cari per kolom",
        )
        hint_col.SetForegroundColour(
            wx.Colour(160, 160, 165) if is_dark else wx.Colour(110, 110, 115)
        )

        crud_sizer.Add(self.btn_create, flag=wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, border=8)
        crud_sizer.Add(self.btn_update, flag=wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, border=8)
        crud_sizer.Add(self.btn_delete, flag=wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, border=18)
        crud_sizer.Add(self.btn_open_url, flag=wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, border=8)
        crud_sizer.Add(self.btn_copy_url, flag=wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, border=16)
        crud_sizer.AddStretchSpacer()
        crud_sizer.Add(hint_col, flag=wx.ALIGN_CENTER_VERTICAL)

        root.Add(crud_sizer, flag=wx.LEFT | wx.RIGHT | wx.TOP | wx.EXPAND, border=12)

        # Bagian Utama: Tabel Virtual + Panel Detail Spesifikasi
        splitter = wx.SplitterWindow(panel, style=wx.SP_3D | wx.SP_LIVE_UPDATE)
        splitter.SetMinimumPaneSize(150)

        self.list_ctrl = VirtualRigPixList(splitter)

        detail_panel = wx.Panel(splitter)
        detail_panel.SetBackgroundColour(card_color)
        detail_sizer = wx.BoxSizer(wx.VERTICAL)
        detail_title = wx.StaticText(detail_panel, label="Detail Spesifikasi (Read)")
        detail_title.SetFont(detail_title.GetFont().Bold())

        self.detail_text = wx.TextCtrl(
            detail_panel,
            value="Pilih baris pada tabel untuk melihat detail spesifikasi teknis.",
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.BORDER_NONE,
        )
        self.detail_text.SetBackgroundColour(card_color)

        detail_sizer.Add(detail_title, flag=wx.LEFT | wx.RIGHT | wx.TOP, border=10)
        detail_sizer.Add(self.detail_text, proportion=1, flag=wx.ALL | wx.EXPAND, border=10)
        detail_panel.SetSizer(detail_sizer)

        splitter.SplitHorizontally(self.list_ctrl, detail_panel, sashPosition=-185)
        root.Add(splitter, proportion=1, flag=wx.ALL | wx.EXPAND, border=12)

        panel.SetSizer(root)

        self.status_bar = self.CreateStatusBar()
        self.status_bar.SetStatusText(f"SQLite: {self.db_path}")

        # Event bindings
        self.brand_choice.Bind(wx.EVT_CHOICE, lambda _e: self._run_find())
        self.search_ctrl.Bind(wx.EVT_TEXT_ENTER, lambda _e: self._run_find())
        self.btn_find.Bind(wx.EVT_BUTTON, lambda _e: self._run_find())
        self.btn_clear.Bind(wx.EVT_BUTTON, self._on_clear)

        self.btn_create.Bind(wx.EVT_BUTTON, self._on_create)
        self.btn_update.Bind(wx.EVT_BUTTON, self._on_update)
        self.btn_delete.Bind(wx.EVT_BUTTON, self._on_delete)
        self.btn_open_url.Bind(wx.EVT_BUTTON, self._on_open_url)
        self.btn_copy_url.Bind(wx.EVT_BUTTON, self._on_copy_url)

        self.list_ctrl.Bind(wx.EVT_LIST_COL_CLICK, self._on_col_click)
        self.list_ctrl.Bind(wx.EVT_LIST_COL_RIGHT_CLICK, self._on_col_right_click)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_select_row)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_DESELECTED, self._on_deselect_row)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_open_url)

    def _on_col_click(self, event: wx.ListEvent) -> None:
        col = event.GetColumn()
        if col < 0 or col >= len(VirtualRigPixList.COLUMNS):
            return
        if self.list_ctrl.sort_col == col:
            self.list_ctrl.sort_asc = not self.list_ctrl.sort_asc
        else:
            self.list_ctrl.sort_col = col
            self.list_ctrl.sort_asc = True

        self.list_ctrl.apply_sort_and_refresh()
        col_name = self.list_ctrl.base_label(col)
        direction = "ASC" if self.list_ctrl.sort_asc else "DESC"
        self.status_bar.SetStatusText(f"Diurutkan berdasarkan '{col_name}' ({direction})")

    def _on_col_right_click(self, event: wx.ListEvent) -> None:
        col = event.GetColumn()
        if col < 0 or col >= len(VirtualRigPixList.COLUMNS):
            return

        col_name = self.list_ctrl.base_label(col)
        has_filter = bool(self.list_ctrl.col_filters.get(col, "").strip())

        menu = wx.Menu()
        item_search = menu.Append(wx.ID_ANY, f"Cari di kolom '{col_name}'...")
        item_sort_asc = menu.Append(wx.ID_ANY, f"Urutkan '{col_name}' (A–Z / Kecil–Besar)")
        item_sort_desc = menu.Append(wx.ID_ANY, f"Urutkan '{col_name}' (Z–A / Besar–Kecil)")
        item_clear_col = None
        if has_filter:
            menu.AppendSeparator()
            item_clear_col = menu.Append(wx.ID_ANY, f"Hapus filter kolom '{col_name}'")

        def handle_search(_evt: wx.CommandEvent) -> None:
            current_val = self.list_ctrl.col_filters.get(col, "")
            dlg = wx.TextEntryDialog(
                self,
                f"Masukkan kata kunci untuk kolom '{col_name}':",
                title=f"Cari Kolom: {col_name}",
                value=current_val,
            )
            if dlg.ShowModal() == wx.ID_OK:
                term = dlg.GetValue().strip()
                if term:
                    self.list_ctrl.col_filters[col] = term
                else:
                    self.list_ctrl.col_filters.pop(col, None)
                self._run_find()
            dlg.Destroy()

        def handle_sort_asc(_evt: wx.CommandEvent) -> None:
            self.list_ctrl.sort_col = col
            self.list_ctrl.sort_asc = True
            self.list_ctrl.apply_sort_and_refresh()

        def handle_sort_desc(_evt: wx.CommandEvent) -> None:
            self.list_ctrl.sort_col = col
            self.list_ctrl.sort_asc = False
            self.list_ctrl.apply_sort_and_refresh()

        menu.Bind(wx.EVT_MENU, handle_search, id=item_search.GetId())
        menu.Bind(wx.EVT_MENU, handle_sort_asc, id=item_sort_asc.GetId())
        menu.Bind(wx.EVT_MENU, handle_sort_desc, id=item_sort_desc.GetId())
        if item_clear_col is not None:
            def handle_clear_col(_evt: wx.CommandEvent) -> None:
                self.list_ctrl.col_filters.pop(col, None)
                self._run_find()
            menu.Bind(wx.EVT_MENU, handle_clear_col, id=item_clear_col.GetId())

        self.PopupMenu(menu)
        menu.Destroy()

    def _reload_brands(self, keep_selection: bool = True) -> None:
        prev = self.brand_choice.GetStringSelection() if keep_selection else "Semua Merek"
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT DISTINCT brand FROM radios WHERE brand IS NOT NULL AND TRIM(brand) != '' ORDER BY brand ASC"
            ).fetchall()
            brands = [r["brand"] for r in rows]
        finally:
            conn.close()

        choices = ["Semua Merek"] + brands
        self.brand_choice.Set(choices)
        if keep_selection and prev in choices:
            self.brand_choice.SetStringSelection(prev)
        else:
            self.brand_choice.SetSelection(0)

    def _run_find(self) -> None:
        brand = self.brand_choice.GetStringSelection()
        keyword = self.search_ctrl.GetValue().strip()

        clauses: list[str] = []
        params: list[Any] = []

        if brand and brand != "Semua Merek":
            clauses.append("r.brand = ?")
            params.append(brand)

        if keyword:
            like = f"%{keyword}%"
            clauses.append(
                "("
                "LOWER(r.brand) LIKE LOWER(?) OR "
                "LOWER(r.model_name) LIKE LOWER(?) OR "
                "LOWER(COALESCE(r.section, '')) LIKE LOWER(?) OR "
                "LOWER(r.detail_url) LIKE LOWER(?) OR "
                "LOWER(COALESCE(s.frequency_range, '')) LIKE LOWER(?) OR "
                "LOWER(COALESCE(s.modes, '')) LIKE LOWER(?) OR "
                "LOWER(COALESCE(s.tx_power, '')) LIKE LOWER(?)"
                ")"
            )
            params.extend([like] * 7)

        sql = """
            SELECT
                r.id,
                r.brand,
                r.section,
                r.model_name,
                r.detail_url,
                s.page_title,
                s.frequency_range,
                s.modes,
                s.tx_power,
                s.year_released,
                s.summary_notes,
                s.specs_json
            FROM radios r
            LEFT JOIN radio_specs s ON s.radio_id = r.id
        """
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY r.id ASC"

        conn = self._connect()
        try:
            fetched = [dict(row) for row in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

        # Terapkan filter pencarian per kolom jika ada
        if self.list_ctrl.col_filters:
            filtered: list[dict[str, Any]] = []
            for rec in fetched:
                matched = True
                for col_idx, term in self.list_ctrl.col_filters.items():
                    cell_val = self.list_ctrl.get_cell_text(rec, col_idx).lower()
                    if term.lower() not in cell_val:
                        matched = False
                        break
                if matched:
                    filtered.append(rec)
            fetched = filtered

        self.current_rows = fetched
        self.list_ctrl.set_rows(fetched)
        self._clear_detail_preview()

        parts: list[str] = []
        if brand and brand != "Semua Merek":
            parts.append(f"Merek: {brand}")
        if keyword:
            parts.append(f"Find: '{keyword}'")
        for col_idx, term in self.list_ctrl.col_filters.items():
            parts.append(f"{self.list_ctrl.base_label(col_idx)}~'{term}'")

        suffix = f" | {' · '.join(parts)}" if parts else ""
        self.status_bar.SetStatusText(f"Menampilkan {len(fetched)} entri{suffix}")

    def _clear_detail_preview(self) -> None:
        self.detail_text.SetValue("Pilih baris pada tabel untuk melihat detail spesifikasi teknis.")

    def _on_clear(self, _event: wx.CommandEvent) -> None:
        self.brand_choice.SetSelection(0)
        self.search_ctrl.SetValue("")
        self.list_ctrl.col_filters.clear()
        self.list_ctrl.sort_col = 0
        self.list_ctrl.sort_asc = True
        idx = self.list_ctrl.GetFirstSelected()
        if idx >= 0:
            self.list_ctrl.Select(idx, on=0)
        self._run_find()
        self.status_bar.SetStatusText(
            f"Filter & sort direset · Menampilkan {len(self.current_rows)} entri"
        )

    def _get_selected_record(self) -> Optional[dict[str, Any]]:
        sel = self.list_ctrl.GetFirstSelected()
        if sel < 0 or sel >= len(self.list_ctrl.rows):
            return None
        return self.list_ctrl.rows[sel]

    def _on_select_row(self, event: wx.ListEvent) -> None:
        idx = event.GetIndex()
        if idx < 0 or idx >= len(self.list_ctrl.rows):
            return
        rec = self.list_ctrl.rows[idx]

        specs_extra = ""
        raw_json = rec.get("specs_json")
        if raw_json:
            try:
                parsed = json.loads(raw_json)
                if isinstance(parsed, dict) and parsed:
                    lines = [f"  • {k}: {v}" for k, v in parsed.items()]
                    specs_extra = "\nAtribut Teknis (specs_json):\n" + "\n".join(lines)
            except Exception:
                pass

        summary = (
            f"ID: {rec['id']}   |   Merek: {rec['brand']}   |   Section: {rec.get('section') or 'General'}\n"
            f"Model: {rec['model_name']}   |   Tahun: {rec.get('year_released') or '-'}\n"
            f"Frekuensi: {rec.get('frequency_range') or '-'}   |   Mode: {rec.get('modes') or '-'}   |   Daya TX: {rec.get('tx_power') or '-'}\n"
            f"URL: {rec['detail_url']}\n"
            f"Catatan: {rec.get('summary_notes') or '-'}"
            f"{specs_extra}"
        )
        self.detail_text.SetValue(summary)

    def _on_deselect_row(self, _event: wx.ListEvent) -> None:
        self._clear_detail_preview()

    def _upsert_specs_row(
        self, conn: sqlite3.Connection, radio_id: int, vals: dict[str, str]
    ) -> None:
        has_any_spec = any(
            vals.get(k)
            for k in ("frequency_range", "modes", "tx_power", "year_released", "summary_notes")
        )
        if not has_any_spec:
            return
        fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        specs_map = {
            k: v
            for k, v in {
                "Frequency": vals.get("frequency_range", ""),
                "Mode": vals.get("modes", ""),
                "TX Power": vals.get("tx_power", ""),
                "Year": vals.get("year_released", ""),
            }.items()
            if v
        }
        conn.execute(
            """
            INSERT INTO radio_specs (
                radio_id, page_title, frequency_range, modes, tx_power,
                year_released, summary_notes, specs_json, fetched_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(radio_id) DO UPDATE SET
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
                f"{vals['brand']} {vals['model_name']}",
                vals.get("frequency_range") or None,
                vals.get("modes") or None,
                vals.get("tx_power") or None,
                vals.get("year_released") or None,
                vals.get("summary_notes") or None,
                json.dumps(specs_map, ensure_ascii=False),
                fetched_at,
            ),
        )

    def _on_create(self, _event: wx.CommandEvent) -> None:
        dlg = RadioRecordDialog(self, title="Tambah Entri Radio (Create)")
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return
        vals = dlg.get_values()
        dlg.Destroy()

        conn = self._connect()
        try:
            cur = conn.execute(
                """
                INSERT INTO radios (brand, section, model_name, detail_url)
                VALUES (?, ?, ?, ?)
                """,
                (vals["brand"], vals["section"], vals["model_name"], vals["detail_url"]),
            )
            radio_id = int(cur.lastrowid)
            self._upsert_specs_row(conn, radio_id, vals)
            conn.commit()
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            wx.MessageBox(
                f"Gagal menambah data (kemungkinan Detail URL sudah ada):\n{exc}",
                "Duplikat / Error SQLite",
                wx.OK | wx.ICON_ERROR,
                self,
            )
            return
        finally:
            conn.close()

        self._reload_brands(keep_selection=True)
        self._run_find()
        self.status_bar.SetStatusText(f"Ditambahkan: {vals['brand']} - {vals['model_name']}")

    def _on_update(self, _event: wx.CommandEvent) -> None:
        rec = self._get_selected_record()
        if not rec:
            wx.MessageBox(
                "Pilih baris data yang ingin diedit terlebih dahulu.",
                "Info",
                wx.OK | wx.ICON_INFORMATION,
                self,
            )
            return

        initial = {
            "brand": str(rec.get("brand") or ""),
            "model_name": str(rec.get("model_name") or ""),
            "section": str(rec.get("section") or "General"),
            "detail_url": str(rec.get("detail_url") or ""),
            "frequency_range": str(rec.get("frequency_range") or ""),
            "modes": str(rec.get("modes") or ""),
            "tx_power": str(rec.get("tx_power") or ""),
            "year_released": str(rec.get("year_released") or ""),
            "summary_notes": str(rec.get("summary_notes") or ""),
        }

        dlg = RadioRecordDialog(
            self, title=f"Edit Entri ID #{rec['id']} (Update)", initial_data=initial
        )
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return
        vals = dlg.get_values()
        dlg.Destroy()

        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE radios
                SET brand = ?, section = ?, model_name = ?, detail_url = ?
                WHERE id = ?
                """,
                (vals["brand"], vals["section"], vals["model_name"], vals["detail_url"], rec["id"]),
            )
            self._upsert_specs_row(conn, int(rec["id"]), vals)
            conn.commit()
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            wx.MessageBox(f"Gagal memperbarui data:\n{exc}", "Error SQLite", wx.OK | wx.ICON_ERROR, self)
            return
        finally:
            conn.close()

        self._reload_brands(keep_selection=True)
        self._run_find()
        self.status_bar.SetStatusText(
            f"Diperbarui: ID #{rec['id']} ({vals['brand']} - {vals['model_name']})"
        )

    def _on_delete(self, _event: wx.CommandEvent) -> None:
        rec = self._get_selected_record()
        if not rec:
            wx.MessageBox(
                "Pilih baris data yang ingin dihapus terlebih dahulu.",
                "Info",
                wx.OK | wx.ICON_INFORMATION,
                self,
            )
            return

        confirm = wx.MessageBox(
            f"Hapus entri berikut dari basis data?\n\nID: {rec['id']}\nMerek: {rec['brand']}\nModel: {rec['model_name']}",
            "Konfirmasi Hapus (Delete)",
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
            self,
        )
        if confirm != wx.YES:
            return

        conn = self._connect()
        try:
            conn.execute("DELETE FROM radios WHERE id = ?", (rec["id"],))
            conn.commit()
        finally:
            conn.close()

        self._reload_brands(keep_selection=True)
        self._run_find()
        self.status_bar.SetStatusText(
            f"Dihapus: ID #{rec['id']} ({rec['brand']} - {rec['model_name']})"
        )

    def _on_open_url(self, _event: wx.Event) -> None:
        rec = self._get_selected_record()
        if not rec:
            wx.MessageBox("Pilih baris data terlebih dahulu.", "Info", wx.OK | wx.ICON_INFORMATION, self)
            return
        url = str(rec.get("detail_url") or "").strip()
        if url:
            webbrowser.open(url)

    def _on_copy_url(self, _event: wx.CommandEvent) -> None:
        rec = self._get_selected_record()
        if not rec:
            wx.MessageBox("Pilih baris data terlebih dahulu.", "Info", wx.OK | wx.ICON_INFORMATION, self)
            return
        url = str(rec.get("detail_url") or "").strip()
        if url and wx.TheClipboard.Open():
            try:
                wx.TheClipboard.SetData(wx.TextDataObject(url))
                self.status_bar.SetStatusText(f"URL disalin: {url}")
            finally:
                wx.TheClipboard.Close()


class RigPixApp(wx.App):
    def OnInit(self) -> bool:
        frame = RigPixMacFrame(DB_PATH)
        frame.Show()
        return True


if __name__ == "__main__":
    app = RigPixApp()
    app.MainLoop()