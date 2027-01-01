"""Rearma `state/history.json` con lo que se envió en la última semana.

    python tools/rebuild_history.py [runs/] [--day AAAA-MM-DD]

El historial guarda el tema de cada envío. Si se corrompe o cambia la forma de calcular los
temas, se puede reconstruir desde los registros de la rama `runs`, que tienen los titulares
de cada hecho elegido.
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path

from newsbot import record
from newsbot.memory import RETENTION_DAYS, Memory


def rebuild(paths: list[Path], today: date, destination: Path | None = None) -> Memory:
    memory = Memory.load(destination)
    memory.entries = []
    first = (today - timedelta(days=RETENTION_DAYS)).isoformat()
    for path in sorted(paths):
        day = path.name.removesuffix(".json.gz")
        if first < day <= today.isoformat():
            memory.remember(record.sent_events(record.load(path)), date.fromisoformat(day))
    return memory


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", default=None, type=Path)
    parser.add_argument("--day", type=date.fromisoformat, help="último día enviado")
    args = parser.parse_args(argv)

    paths = sorted((args.directory or record.runs_dir()).glob("*.json.gz"))
    if not paths:
        print("no hay corridas registradas")
        return 1
    today = args.day or date.fromisoformat(paths[-1].name.removesuffix(".json.gz"))
    memory = rebuild(paths, today)
    memory.save(today)
    print(f"{memory.path}: {len(memory.entries)} hechos enviados hasta el {today}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
