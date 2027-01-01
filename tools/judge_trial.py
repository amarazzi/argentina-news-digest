"""Prueba del juez editorial sobre días ya vividos, sin enviar nada.

    python tools/judge_trial.py runs/ --from 2026-12-01 --to 2026-12-30 --out prueba/

Corre cada día dos veces con el código de hoy: una con el curador determinístico y otra con
el juez. Cada uno arrastra su propia memoria, como si hubiera estado prendido todo el mes: si
compartieran el historial, el juez vería como repetido lo que él nunca eligió.

Deja `informe.md` para leer y `veredictos.json` con todo lo que dijo el juez. Necesita
`GEMINI_API_KEY` y hace una llamada por día (dos si la respuesta no sirve).
"""

from __future__ import annotations

import argparse
import json
import logging
import tempfile
import time
from collections import Counter
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
from pathlib import Path

from newsbot import judge as judging
from newsbot import llm, record
from newsbot.cli import curate_run
from newsbot.config import Settings, Window
from newsbot.identity import event_id
from newsbot.memory import RETENTION_DAYS, Memory
from newsbot.models import Event

log = logging.getLogger("judge_trial")

SHORT_DAY = 3
# Dos días seguidos sin juez casi siempre es la cuota agotada: seguir sólo la gasta.
MAX_FAILURES = 2


@dataclass
class Day:
    day: str
    curator: list[Event]
    judge: list[Event]
    verdicts: dict[str, judging.Verdict]
    candidates: list[Event]


class Track:
    """Una línea de tiempo con su propia memoria."""

    def __init__(self, seed: list[tuple[date, list[Event]]], folder: Path, name: str) -> None:
        self.path = folder / f"{name}.json"
        memory = Memory(path=self.path, entries=[])
        for day, events in seed:
            memory.remember(events, day)
        memory.save(seed[-1][0] if seed else date.min + timedelta(days=RETENTION_DAYS))

    def memory(self) -> Memory:
        return Memory.load(self.path)

    def sent(self, events: list[Event], day: date, summaries: dict[str, str]) -> None:
        memory = self.memory()
        memory.remember(events, day, summaries)
        memory.save(day)


def run_days(paths: list[Path], seed_paths: list[Path], settings: Settings, pause: float):
    """Genera un `Day` por jornada juzgada. Corta si el juez deja de contestar."""
    seed = [(_day(p), record.sent_events(record.load(p))) for p in seed_paths]
    failures = 0
    with tempfile.TemporaryDirectory() as folder:
        curator = Track(seed, Path(folder), "curador")
        judge = Track(seed, Path(folder), "juez")
        for index, path in enumerate(paths):
            if index:
                time.sleep(pause)
            day = _day(path)
            data = record.load(path)
            articles, vectors = record.articles_of(data), record.vectors_of(data)
            window = Window.day(day)

            judged = curate_run(
                articles, window, replace(settings, judge=True), judge.memory(), vectors
            )
            if not judged.verdicts:
                failures += 1
                log.warning("%s: el juez no contestó, el día no cuenta", day)
                if failures >= MAX_FAILURES:
                    log.warning("corto acá: seguí después con --from %s", day)
                    return
                continue
            failures = 0
            plain = curate_run(
                articles, window, replace(settings, judge=False), curator.memory(), vectors
            )
            chosen = judged.digest.events
            judge.sent(chosen, day, judging.summaries(chosen, judged.verdicts))
            curator.sent(plain.digest.events, day, {})
            candidates = [e for e in judged.ranked if event_id(e) in judged.verdicts]
            log.info("%s: curador %d, juez %d", day, len(plain.digest.events), len(chosen))
            yield Day(day.isoformat(), plain.digest.events, chosen, judged.verdicts, candidates)


def _day(path: Path) -> date:
    return date.fromisoformat(path.name.removesuffix(".json.gz"))


def report(days: list[Day]) -> str:
    """El informe en Markdown: totales primero y después cada día, con el motivo del juez."""
    lines = ["# Prueba del juez editorial", ""]
    if not days:
        return "\n".join([*lines, "El juez no contestó ningún día.", ""])
    by_category: Counter[str] = Counter()
    for day in days:
        by_category.update(day.verdicts[event_id(e)].categoria for e in day.judge)
    lines += [
        f"{len(days)} días, del {days[0].day} al {days[-1].day}.",
        "",
        "| | Curador | Juez |",
        "| --- | --- | --- |",
        f"| Noticias | {sum(len(d.curator) for d in days)} | {sum(len(d.judge) for d in days)} |",
        f"| Días con {SHORT_DAY} o menos | {_short(days, 'curator')} | {_short(days, 'judge')} |",
        f"| Días vacíos | {sum(not d.curator for d in days)} | {sum(not d.judge for d in days)} |",
        "",
        "Lo que eligió el juez: "
        + (", ".join(f"{name} {n}" for name, n in by_category.most_common()) or "nada")
        + ".",
        "",
    ]
    for day in days:
        lines += _day_report(day)
    return "\n".join(lines)


def _short(days: list[Day], who: str) -> int:
    return sum(len(getattr(d, who)) <= SHORT_DAY for d in days)


def _day_report(day: Day) -> list[str]:
    curator, judge = ({event_id(e) for e in events} for events in (day.curator, day.judge))
    groups = (
        ("Los dos", [e for e in day.judge if event_id(e) in curator]),
        ("Sólo el juez", [e for e in day.judge if event_id(e) not in curator]),
        ("Sólo el curador", [e for e in day.curator if event_id(e) not in judge]),
        (
            "Afuera en los dos, con importancia 6 o más",
            [
                e
                for e in day.candidates
                if event_id(e) not in curator | judge
                and day.verdicts[event_id(e)].importancia >= 6
            ],
        ),
    )
    lines = [f"## {day.day}", ""]
    for title, events in groups:
        if events:
            lines += [f"**{title}**", *(_line(e, day.verdicts) for e in events), ""]
    return lines


def _line(event: Event, verdicts: dict[str, judging.Verdict]) -> str:
    title = event.lead.title.replace("\n", " ")
    verdict = verdicts.get(event_id(event))
    if not verdict:
        # Las dos memorias divergen: el juez puede no haber visto este grupo.
        return f"- {title} _(el juez no lo evaluó)_"
    extra = ", anticipo" if verdict.es_anticipo else ""
    return (
        f"- **{verdict.importancia}** {title} _({verdict.categoria}, {verdict.ambito}, "
        f"{verdict.relacion}{extra}: {verdict.motivo})_"
    )


def payload(days: list[Day]) -> list[dict]:
    return [
        {
            "dia": day.day,
            "curador": [event_id(e) for e in day.curator],
            "juez": [event_id(e) for e in day.judge],
            "titulares": {
                event_id(e): e.lead.title for e in [*day.candidates, *day.curator]
            },
            "veredictos": [asdict(v) for v in day.verdicts.values()],
        }
        for day in days
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--from", dest="first", type=date.fromisoformat, required=True)
    parser.add_argument("--to", dest="last", type=date.fromisoformat, required=True)
    parser.add_argument("--out", type=Path, default=Path("prueba"))
    parser.add_argument("--pause", type=float, default=15.0, help="segundos entre llamadas")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("newsbot.memory").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    settings = Settings.from_env()
    if not settings.llm:
        print("falta GEMINI_API_KEY")
        return 1
    # Sin modelos de respaldo: mezclar veredictos de dos modelos no mediría a ninguno.
    llm.FALLBACK_MODELS = {}

    paths = sorted(args.directory.glob("*.json.gz"))
    chosen = [p for p in paths if args.first <= _day(p) <= args.last]
    horizon = args.first - timedelta(days=RETENTION_DAYS)
    seed = [p for p in paths if horizon <= _day(p) < args.first]
    if not chosen:
        print("no hay corridas registradas en esas fechas")
        return 1

    args.out.mkdir(parents=True, exist_ok=True)
    days: list[Day] = []
    for day in run_days(chosen, seed, settings, args.pause):
        days.append(day)
        # Se escribe en cada vuelta: si se corta a la mitad, lo ya gastado no se pierde.
        (args.out / "informe.md").write_text(report(days), encoding="utf-8")
        (args.out / "veredictos.json").write_text(
            json.dumps(payload(days), ensure_ascii=False, indent=1), encoding="utf-8"
        )
    print(f"{len(days)} de {len(chosen)} días juzgados; tokens: {llm.USAGE}")
    return 0 if days else 1


if __name__ == "__main__":
    raise SystemExit(main())
