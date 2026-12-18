# -*- coding: utf-8 -*-
"""AydaAltTab — точка входа."""
import os
import sys

# Запуск из исходников: зависимости лежат в папке lib рядом (run.bat ставит их туда).
# Добавляем её сами — так работает и перезапуск от администратора, где PYTHONPATH не передаётся.
if not getattr(sys, "frozen", False):
    _lib = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib")
    if os.path.isdir(_lib) and _lib not in sys.path:
        sys.path.insert(0, _lib)

from app.main import run  # noqa: E402

if __name__ == "__main__":
    sys.exit(run())
