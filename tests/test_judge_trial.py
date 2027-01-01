import json
from datetime import datetime

import pytest

from newsbot import judge, llm, record
from newsbot.config import TIMEZONE
from newsbot.identity import event_id
from newsbot.models import Article, Event
from tools import judge_trial

LEY = "El Senado aprobó la ley de financiamiento universitario"
BODA = "Tini Stoessel y Rodrigo De Paul celebraron su casamiento"


def corrida(folder, day: str, *titles: str) -> None:
    when = datetime.fromisoformat(f"{day}T10:00").replace(tzinfo=TIMEZONE)
    events = [
        Event(
            title=title,
            articles=[
                Article(f"{title} {extra}", f"https://m{i}.com/{n}", f"M{i}", "ar", when)
                for i, extra in enumerate(("hoy", "anoche", "finalmente", "ayer"))
            ],
        )
        for n, title in enumerate(titles)
    ]
    articles = [a for e in events for a in e.articles]
    data = record.payload(label=day, day=day, articles=articles, ranked=events, chosen=[])
    record.save(data, folder)


def contesta(prompt: str, **_) -> str:
    """Un juez de mentira: la ley es un 8 y todo lo demás un 2 de espectáculos."""
    answers = []
    for group in prompt.split("Grupos de hoy:")[1].split("- id: ")[1:]:
        ley = "Senado" in group
        answers.append(
            {
                "id": group.split(" ")[0],
                "categoria": "politica" if ley else "espectaculos",
                "ambito": "nacional",
                "importancia": 8 if ley else 2,
                "relacion": "nueva",
                "es_anticipo": False,
                "resumen": "r",
                "motivo": "porque sí",
            }
        )
    return json.dumps(answers)


@pytest.fixture
def entorno(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "clave")
    monkeypatch.setattr(llm, "FALLBACK_MODELS", llm.FALLBACK_MODELS)
    return tmp_path


def correr(folder, first: str, last: str) -> int:
    out = str(folder / "out")
    args = [str(folder), "--from", first, "--to", last, "--out", out, "--pause", "0"]
    return judge_trial.main(args)


def test_informe_separa_lo_que_eligio_cada_uno(entorno, monkeypatch):
    corrida(entorno, "2026-12-01", LEY, BODA)
    monkeypatch.setattr(judge, "complete", contesta)

    assert correr(entorno, "2026-12-01", "2026-12-01") == 0
    informe = (entorno / "out" / "informe.md").read_text()
    both, only_curator = informe.split("**Sólo el curador**")
    assert "| Noticias | 2 | 1 |" in informe
    assert LEY in both.split("**Los dos**")[1]
    assert BODA in only_curator
    assert "porque sí" in only_curator


def test_cada_uno_arrastra_su_propia_memoria(entorno, monkeypatch):
    """La boda la mandó el curador y no el juez: al día siguiente sólo él la da por contada."""
    corrida(entorno, "2026-12-01", LEY, BODA)
    corrida(entorno, "2026-12-02", BODA)
    monkeypatch.setattr(judge, "complete", contesta)

    assert correr(entorno, "2026-12-01", "2026-12-02") == 0
    second = json.loads((entorno / "out" / "veredictos.json").read_text())[1]
    assert second["curador"] == []
    assert len(second["veredictos"]) == 1


def test_corta_si_el_juez_deja_de_contestar(entorno, monkeypatch):
    for day in ("2026-12-01", "2026-12-02", "2026-12-03"):
        corrida(entorno, day, LEY)
    calls = []

    def caido(prompt, **_):
        calls.append(1)
        raise llm.LLMError("429")

    monkeypatch.setattr(judge, "complete", caido)
    assert correr(entorno, "2026-12-01", "2026-12-03") == 1
    assert len(calls) == 4  # dos intentos por día, y no llega al tercero


def test_sent_events_rearma_los_grupos_enviados(tmp_path):
    corrida(tmp_path, "2026-12-01", LEY)
    data = record.load(tmp_path / "2026-12-01.json.gz")
    data["elegidos"] = [data["ranking"][0]["id"]]
    assert [event_id(e) for e in record.sent_events(data)] == data["elegidos"]
