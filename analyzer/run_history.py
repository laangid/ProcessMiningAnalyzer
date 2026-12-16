"""Riwayat run discovery (beserta evaluasinya) dan tabel perbandingannya, tanpa GUI.

Riwayat hanya hidup di memori: arsip catatan run yang sudah selesai (angka dan teks, bukan model).
Tabel perbandingan: baris = parameter, kolom = run.
"""

from __future__ import annotations

import copy
import csv
import io
import json
from dataclasses import dataclass, replace

from .discovery import RunRecord, get_algorithm
from .evaluation import DISPLAY_ORDER, OK
from .filters import stack_from_dict
from .formatting import fmt_dec, fmt_int, fmt_ts_utc
from .model_export import atomic_bytes

NOT_EVALUATED = "belum dievaluasi"
PARTIAL = "hasil sebagian"
NO_FILTER = "tanpa filter"
METRIC_LABELS = {"soundness": "Soundness", "fitness": "Fitness", "precision": "Precision",
                 "generalization": "Generalization", "simplicity": "Simplicity"}


@dataclass(frozen=True)
class RunEntry:
    number: int                     # berurutan, tidak dipakai ulang setelah dihapus
    record: RunRecord
    evaluation: dict | None = None  # salinan EvaluationResult.to_dict()

    @property
    def title(self) -> str:
        return f"#{self.number} {self.record.algorithm_label}"


class RunHistory:
    def __init__(self):
        self._entries: list[RunEntry] = []
        self._last_number = 0

    @property
    def entries(self) -> tuple:
        return tuple(self._entries)

    def __len__(self) -> int:
        return len(self._entries)

    def add(self, record: RunRecord) -> int:
        self._last_number += 1
        self._entries.append(RunEntry(self._last_number, record))
        return self._last_number

    def set_evaluation(self, number: int | None, evaluation: dict) -> bool:
        """Pasang/timpa evaluasi run `number`. False bila run itu sudah dihapus dari riwayat."""
        for i, entry in enumerate(self._entries):
            if entry.number == number:
                self._entries[i] = replace(entry, evaluation=copy.deepcopy(evaluation))
                return True
        return False

    def remove(self, numbers) -> int:
        drop = set(numbers)
        before = len(self._entries)
        self._entries = [e for e in self._entries if e.number not in drop]
        return before - len(self._entries)

    def clear(self) -> None:
        self._entries = []


# ==================================================================== tabel
def _filter_json(record: RunRecord) -> str:
    return json.dumps(record.filter_stack, sort_keys=True, ensure_ascii=False)


def logs_differ(entries) -> bool:
    """True bila run-run itu tidak memakai log yang sama (file, filter stack, case/event)."""
    return len({(e.record.source_name, _filter_json(e.record), e.record.cases, e.record.events)
                for e in entries}) > 1


def _filter_text(record: RunRecord) -> str:
    try:
        lines = [f.label() for f in stack_from_dict(record.filter_stack)]
    except Exception:  # catatan run tetap tampil walau stack tak terbaca
        return "(deskripsi filter tidak tersedia)"
    return "\n".join(f"{i}) {t}" for i, t in enumerate(lines, 1)) if lines else NO_FILTER


def _metric_text(entry: RunEntry, key: str) -> str:
    if entry.evaluation is None:
        return NOT_EVALUATED
    m = entry.evaluation["metrics"].get(key)
    if m is None:
        return NOT_EVALUATED
    if m["status"] != OK:
        text = f"N/A — {m['error']}"
    else:
        text = m["label"] if key == "soundness" else fmt_dec(m["value"], 4)
    return f"{text} ({PARTIAL})" if entry.evaluation.get("stopped_by_user") else text


_ROWS = (
    ("Algoritma", lambda e: e.record.algorithm_label),
    ("Parameter", lambda e: get_algorithm(e.record.algorithm).params_text()),
    ("Log", lambda e: e.record.source_name or "-"),
    ("Filter stack", lambda e: _filter_text(e.record)),
    ("Case / event", lambda e: f"{fmt_int(e.record.cases)} / {fmt_int(e.record.events)}"),
    ("Waktu run", lambda e: fmt_ts_utc(e.record.started_at)),
    ("Place", lambda e: fmt_int(e.record.counts.places)),
    ("Transition berlabel", lambda e: fmt_int(e.record.counts.labeled_transitions)),
    ("Transition silent", lambda e: fmt_int(e.record.counts.silent_transitions)),
    ("Arc", lambda e: fmt_int(e.record.counts.arcs)),
    ("Initial → final marking", lambda e: f"{e.record.initial_marking} → {e.record.final_marking}"),
) + tuple((METRIC_LABELS[k], lambda e, k=k: _metric_text(e, k)) for k in DISPLAY_ORDER)

ROW_LABELS = tuple(label for label, _ in _ROWS)


def comparison_rows(entries) -> list:
    """[(label baris, [teks format UI per run])]."""
    return [(label, [fn(e) for e in entries]) for label, fn in _ROWS]


# ==================================================================== CSV (format mesin)
def _csv_column(entry: RunEntry) -> dict:
    r, c, ev = entry.record, entry.record.counts, entry.evaluation
    col = {
        "algorithm": r.algorithm,
        "parameters": json.dumps(r.parameters, sort_keys=True),
        "pm4py_defaults": json.dumps(get_algorithm(r.algorithm).pm4py_defaults(), sort_keys=True),
        "log": r.source_name or "",
        "filter_stack": _filter_json(r),
        "cases": r.cases,
        "events": r.events,
        "started_at_utc": r.started_at_text(),
        "places": c.places,
        "transitions_labeled": c.labeled_transitions,
        "transitions_silent": c.silent_transitions,
        "arcs": c.arcs,
        "initial_marking": r.initial_marking,
        "final_marking": r.final_marking,
    }
    metrics = ev["metrics"] if ev else {}
    for key in DISPLAY_ORDER:
        m = metrics.get(key)
        value = None if m is None else m["value"]
        col[key] = "" if value is None else (str(value).lower() if isinstance(value, bool) else repr(float(value)))
        col[f"{key}_error"] = "" if m is None or m["status"] == OK else (m["error"] or "")
    col["evaluation_stopped_by_user"] = "" if ev is None else str(bool(ev.get("stopped_by_user"))).lower()
    return col


def csv_text(entries) -> str:
    columns = [_csv_column(e) for e in entries]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(["parameter"] + [f"run_{e.number}" for e in entries])
    if columns:
        for name in columns[0]:
            writer.writerow([name] + [c[name] for c in columns])
    return out.getvalue()


def write_csv(entries, path: str) -> int:
    """Tulis CSV perbandingan (utf-8-sig). Return jumlah run."""
    entries = list(entries)
    atomic_bytes(path, csv_text(entries).encode("utf-8-sig"))
    return len(entries)
