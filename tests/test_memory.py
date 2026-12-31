from datetime import date, datetime

from newsbot.config import TIMEZONE
from newsbot.curate import cluster
from newsbot.memory import Entry, Memory, drop_repeats
from newsbot.models import Article

WHEN = datetime(2026, 9, 8, 10, 0, tzinfo=TIMEZONE)


def events(*titles: str):
    articles = [
        Article(title=t, url=f"https://d{i}.com/x", source=f"D{i}", scope="ar", published=WHEN)
        for i, t in enumerate(titles)
    ]
    return cluster(articles)


def test_no_repite_el_hecho_al_dia_siguiente(tmp_path):
    path = tmp_path / "history.json"
    ayer = events("El Gobierno denunciará penalmente a la petrolera Navitas por Malvinas")

    memory = Memory.load(path)
    memory.remember(ayer, date(2026, 9, 7))
    memory.save(date(2026, 9, 7))

    hoy = events(
        "El Gobierno denunció penalmente a las petroleras que operan en Malvinas",
        "El INDEC publicó la inflación de agosto",
    )
    quedan = drop_repeats(hoy, Memory.load(path))

    assert [e.title for e in quedan] == ["El INDEC publicó la inflación de agosto"]


def test_un_hecho_nuevo_no_se_bloquea_por_vocabulario_generico(tmp_path):
    """Compartir "Gobierno" y "anunció" con algo de la semana pasada no lo hace repetido."""
    path = tmp_path / "history.json"
    memory = Memory.load(path)
    memory.remember(
        events("El Gobierno anunció un aumento para los jubilados"), date(2026, 9, 7)
    )
    memory.save(date(2026, 9, 7))

    hoy = events("El Gobierno anunció un aumento en las tarifas de luz y gas")
    assert drop_repeats(hoy, Memory.load(path)) == hoy


def test_una_repeticion_no_modifica_el_recuerdo(tmp_path):
    """El recuerdo es de lo que se envió. Reescribirlo con cada repetición lo hacía derivar
    ("Lijo y la causa Adorni" terminó siendo un tema sobre veredas) y no vencer nunca."""
    memory = Memory.load(tmp_path / "history.json")
    memory.remember(
        events("El Gobierno denunció a las petroleras que operan en Malvinas"),
        date(2026, 9, 7),
    )
    antes = (memory.entries[0].day, set(memory.entries[0].topic))

    hoy = events("El Gobierno denunció penalmente a las petroleras de Malvinas")
    assert drop_repeats(hoy, memory) == []
    assert (memory.entries[0].day, memory.entries[0].topic) == antes


def test_un_recuerdo_de_una_sola_raiz_no_tapa_todo_lo_que_la_nombra(tmp_path):
    memory = Memory(
        path=tmp_path / "history.json", entries=[Entry("2026-12-27", {"cuba"}, set())]
    )
    hoy = events("Milei se mostró con Trump y respaldó el ataque a Cuba")
    assert drop_repeats(hoy, memory) == hoy


def test_el_fallo_en_una_causa_ya_contada_es_un_hecho_nuevo(tmp_path):
    memory = Memory.load(tmp_path / "history.json")
    memory.remember(
        events("La Procuración dictaminó contra una nueva reelección de Gildo Insfrán en Formosa"),
        date(2026, 12, 15),
    )
    hoy = events("La Corte Suprema falló contra la reelección de Gildo Insfrán en Formosa")
    assert drop_repeats(hoy, memory) == hoy


def test_dos_hechos_distintos_con_un_protagonista_en_comun_pasan(tmp_path):
    path = tmp_path / "history.json"
    memory = Memory.load(path)
    memory.remember(
        events("Milei encabezó el acto de cierre de campaña en Córdoba con Bullrich"),
        date(2026, 9, 7),
    )
    memory.save(date(2026, 9, 7))

    hoy = events("Milei vetó la ley de financiamiento universitario aprobada por el Senado")
    assert drop_repeats(hoy, Memory.load(path)) == hoy


def test_el_historial_vencido_se_descarta(tmp_path):
    path = tmp_path / "history.json"
    memory = Memory.load(path)
    memory.remember(events("El Gobierno denunció a las petroleras de Malvinas"), date(2026, 8, 1))
    memory.save(date(2026, 9, 7))

    assert Memory.load(path).entries == []


def test_la_retencion_dura_exactamente_una_semana(tmp_path):
    path = tmp_path / "history.json"
    memory = Memory.load(path)
    memory.remember(events("El Gobierno denunció a las petroleras de Malvinas"), date(2026, 9, 1))
    memory.save(date(2026, 9, 8))

    assert Memory.load(path).entries == []


def test_un_historial_corrupto_no_rompe_la_corrida(tmp_path, caplog):
    path = tmp_path / "history.json"
    path.write_text("{roto")

    assert Memory.load(path).entries == []
    assert "no pude leer el historial" in caplog.text


def test_sin_historial_no_filtra_nada(tmp_path):
    hoy = events("El INDEC publicó la inflación de agosto")
    assert drop_repeats(hoy, Memory.load(tmp_path / "vacio.json")) == hoy


def test_nombrar_un_fallo_viejo_no_es_un_hecho_nuevo(tmp_path):
    memory = Memory.load(tmp_path / "history.json")
    memory.remember(
        events("Argentina enfrenta una cita ante la Corte Suprema de Estados Unidos por YPF"),
        date(2026, 12, 1),
    )
    hoy = events("YPF: Argentina pidió a la Corte Suprema no revisar el fallo que anuló la condena")
    assert drop_repeats(hoy, memory) == []
