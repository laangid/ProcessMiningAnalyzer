"""Fixture bersama pytest.

Satu proses pytest membuat banyak MainWindow. Menutup jendela saat masih ada job (mis. statistik)
memanggil worker.stop_accepting() (perilaku aplikasi: tidak ada job baru selama menunggu
ditutup). Setelah setiap test, penerimaan job dipulihkan supaya test berikutnya mulai bersih.
"""

import pytest


@pytest.fixture(autouse=True)
def _worker_accepting_reset():
    yield
    try:
        from gui import worker
    except ImportError:  # PySide6 tidak terpasang: test GUI di-skip
        return
    worker.resume_accepting()
