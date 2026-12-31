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
from newsbot.models import Event


def sent_events(data: dict) -> list[Event]:
    by_title = {}
    for article in record.articles_of(data):
        by_title.setdefault(article.title, article)
    ranking = {e["id"]: e for e in data["ranking"]}
    events = []
    for event_id in data["elegidos"]:
        titles = ranking.get(event_id, {}).get("titulares", [])
        articles = [by_title[t] for t in titles if t in by_title]
        if articles:
            event = Event(title="", articles=articles)
            event.title = event.lead.title
            events.append(event)
    return events


def rebuild(paths: list[Path], today: date, destination: Path | None = None) -> Memory:
    memory = Memory.load(destination)
    memory.entries = []
    first = (today - timedelta(days=RETENTION_DAYS)).isoformat()
    for path in sorted(paths):
        day = path.name.removesuffix(".json.gz")
        if first < day <= today.isoformat():
            memory.remember(sent_events(record.load(path)), date.fromisoformat(day))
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
