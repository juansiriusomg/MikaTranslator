"""Measure direct CPU translation from eight secondary languages on synthetic dialogue."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import json
import os
import re
import threading
import time
import unicodedata

import psutil

from app.resources import MIB, lower_priority
from app.translation import Translator, TranslationError


@dataclass(frozen=True)
class Dialogue:
    original: str
    reference: str
    markers: dict[str, tuple[str, ...]]
    review: str
    name: str = "Mina"
    unsupported: dict[str, tuple[str, ...]] = field(default_factory=dict)


CASES = {
    "fr": Dialogue(
        "Mina, mets les 3 clés dans le tiroir de gauche. Ne ferme pas la porte.",
        "Mina, pon las tres llaves en el cajón de la izquierda. No cierres la puerta.",
        {"llaves": ("llave",), "cajón": ("cajón", "gaveta"), "izquierda": ("izquierda", "izquierdo"),
         "puerta": ("puerta",), "negación": ("no cierres", "no cierre", "no cerrar", "puerta abierta", "abierta la puerta")},
        "Las tres llaves van al cajón de la izquierda y la puerta se queda abierta.",
    ),
    "pt": Dialogue(
        "Mina, leve 3 lanternas para a ponte velha. Eu espero aqui.",
        "Mina, lleva tres linternas al puente viejo. Yo espero aquí.",
        {"linternas": ("linterna", "farol", "lámpara"), "puente": ("puente",),
         "antigüedad": ("viejo", "antiguo"), "espera aquí": ("espero aquí", "esperaré aquí", "me quedo aquí", "esperar aquí")},
        "Mina lleva las linternas al puente viejo. La persona que habla espera donde está.",
    ),
    "it": Dialogue(
        "Mina, resta qui per 3 minuti. Vado a chiamare il medico.",
        "Mina, quédate aquí tres minutos. Voy a llamar al médico.",
        {"tiempo": ("minuto",), "espera aquí": ("quédate aquí", "queda aquí", "espera aquí", "permanece aquí"),
         "médico": ("médico", "doctor"), "llamada": ("llamar", "llamo", "buscar", "llamaré")},
        "Mina se queda tres minutos. Quien habla irá a llamar al médico.",
    ),
    "de": Dialogue(
        "Mina, warte 3 Minuten am Bahnhof. Steig nicht in den Zug.",
        "Mina, espera tres minutos en la estación. No subas al tren.",
        {"tiempo": ("minuto",), "estación": ("estación",), "tren": ("tren",),
         "prohibición": ("no subas", "no te subas", "no suba", "no tomes", "no entres", "no abordes", "no montes")},
        "La espera es de tres minutos en la estación. Se le prohíbe subir al tren.",
    ),
    "zh": Dialogue(
        "米娜，把3封信交给医生。别让门口的守卫看到。",
        "Mina, entrégale tres cartas al médico. Que el guardia de la entrada no te vea.",
        {"cartas": ("cartas", "misivas"), "médico": ("médico", "doctor"),
         "guardia": ("guardia", "vigilante", "centinela"), "ocultación": ("no vea", "no te vea", "no las vea", "no lo vea", "sin que", "no dejes")},
        "El médico recibe tres cartas. Hay que evitar que el guardia de la entrada vea la entrega.",
        "米娜",
    ),
    "zh-tr": Dialogue(
        "米娜，把3張車票放進背包。別丟掉那張地圖。",
        "Mina, mete los tres boletos en la mochila. No tires ese mapa.",
        {"boletos": ("boletos", "billetes", "tickets", "pasajes"), "mochila": ("mochila",), "mapa": ("mapa",),
         "conservación": ("no tires", "no tire", "no botes", "no deseches", "no arrojes", "conserva", "guarda")},
        "Los boletos van a la mochila y el medio de transporte queda abierto. El mapa se debe conservar.",
        "米娜",
        {"medio de transporte genérico": ("autobús", "tren", "avión", "barco", "metro", "tranvía")},
    ),
    "ko": Dialogue(
        "미나, 3층에서 기다려. 문은 잠그지 마.",
        "Mina, espera en el tercer piso. No cierres la puerta con llave.",
        {"lugar": ("piso", "planta", "nivel"), "espera": ("espera", "aguarda"), "puerta": ("puerta",),
         "cerradura": ("llave", "cerradura", "cerrojo", "bloquees", "traba", "tranc"),
         "prohibición": ("no cierres", "no cierre", "no bloquees", "no pongas", "sin llave", "no eches", "no trabes", "no tranques")},
        "La espera es en el tercer piso y la puerta debe quedar sin llave.",
        "미나",
    ),
    "ru": Dialogue(
        "Мина, принеси 3 полотенца. Вода слишком холодная.",
        "Mina, trae tres toallas. El agua está demasiado fría.",
        {"toallas": ("toalla",), "agua": ("agua",), "frío excesivo": ("demasiado fría", "muy fría", "excesivamente fría")},
        "Mina tiene que traer tres toallas. El agua está demasiado fría.",
        "Мина",
    ),
}


def normalize(text: str) -> str:
    plain = unicodedata.normalize("NFD", text.casefold())
    return " ".join("".join(char for char in plain if not unicodedata.combining(char)).split())


def check_markers(case: Dialogue, result: str, language: str) -> dict[str, bool]:
    text = normalize(result)
    quantity = r"(?<!\d)3(?!\d)|\btres\b"
    if language == "ko":
        quantity = r"(?<!\d)3(?!\d)|\btercer[oa]?\b"
    markers = {"nombre": bool(re.search(r"\bmina\b", text)), "número": bool(re.search(quantity, text))}
    markers.update({key: any(normalize(word) in text for word in terms) for key, terms in case.markers.items()})
    markers.update({key: not any(re.search(rf"\b{re.escape(normalize(word))}\b", text) for word in terms)
                    for key, terms in case.unsupported.items()})
    return markers


def watch(translator: Translator, stop: threading.Event, stats: dict, stop_ram: int, deadline: float):
    while not stop.is_set():
        available = psutil.virtual_memory().available // MIB
        stats["minimum_available_mib"] = min(stats["minimum_available_mib"], available)
        try:
            pid = translator.pid
        except AttributeError:
            # The worker can clear its process handle while it is shutting down.
            break
        if pid is not None:
            try:
                child = psutil.Process(pid)
                if child.ppid() != os.getpid():
                    break
                stats["server_pid"] = pid
                usage = child.memory_info()
                stats["samples"] += 1
                stats["rss_peak_mib"] = max(stats["rss_peak_mib"], usage.rss // MIB)
                private = getattr(usage, "private", None)
                if private is not None:
                    stats["private_peak_mib"] = max(stats["private_peak_mib"] or 0, private // MIB)
                if available < stop_ram or time.monotonic() > deadline:
                    stats["interrupted"] = "RAM" if available < stop_ram else "tiempo"
                    child.kill()
                    break
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        stop.wait(0.25)


def emit(data: dict) -> None:
    print(json.dumps(data, ensure_ascii=False), flush=True)


def evaluate(languages, reserve_mib, stop_ram_mib, context_tokens, deadline_seconds) -> int:
    translator = Translator({"backend": "cpu", "memory_floor_mib": reserve_mib,
                             "context_tokens": context_tokens, "threads": 3})
    baseline = psutil.virtual_memory().available // MIB
    stats = {"minimum_available_mib": baseline, "rss_peak_mib": 0,
             "private_peak_mib": None, "samples": 0, "interrupted": None, "server_pid": None}
    stop = threading.Event()
    started = time.monotonic()
    monitor = threading.Thread(target=watch, args=(translator, stop, stats, stop_ram_mib, started + deadline_seconds), daemon=True)
    monitor.start()
    completed = set()
    failures = 0
    global_error = None
    loaded_at = None
    engine_pid = None
    try:
        with translator:
            engine_pid = translator.pid
            loaded_at = round(time.monotonic() - started, 3)
            for language in languages:
                case = CASES[language]
                result = {"source": language, "target": "es", "original": case.original,
                          "reference": case.reference, "criterio_de_revisión": case.review}
                try:
                    translated = translator.translate(case.original, language, "es", glossary={case.name: "Mina"})
                    markers = check_markers(case, translated, language)
                    result.update(translation=translated, marcadores=markers, inferencia=translator.last_metrics,
                                  status="traducido" if all(markers.values()) else "revisión")
                except TranslationError as exc:
                    failures += 1
                    result.update(status="error", error=str(exc))
                emit(result)
                completed.add(language)
                if translator.pid is None or stats["interrupted"]:
                    break
    except TranslationError as exc:
        global_error = str(exc)
    finally:
        stop.set()
        monitor.join(timeout=2)
    for language in languages:
        if language not in completed:
            failures += 1
            emit({"source": language, "target": "es", "status": "pendiente",
                  "error": global_error or "La prueba se interrumpió."})
    sampled_pid = stats.pop("server_pid")
    engine_pid = engine_pid or sampled_pid
    released = engine_pid is None or not psutil.pid_exists(engine_pid)
    emit({"resumen": {**stats, "modelo": translator.model_path.name, "backend": translator.backend,
                      "baseline_available_mib": baseline, "after_available_mib": psutil.virtual_memory().available // MIB,
                      "startup_s": loaded_at, "elapsed_s": round(time.monotonic() - started, 3),
                      "engine_released": released, "failures": failures}})
    return 1 if failures or stats["interrupted"] or not released else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--languages", nargs="+", type=str.lower, choices=tuple(CASES), default=tuple(CASES))
    parser.add_argument("--reserve-mib", type=int, default=3400)
    parser.add_argument("--stop-ram-mib", type=int, default=1900)
    parser.add_argument("--context-tokens", type=int, default=1024)
    parser.add_argument("--max-seconds", type=float, default=110)
    args = parser.parse_args()
    if not 1500 <= args.stop_ram_mib <= args.reserve_mib or args.max_seconds <= 0:
        parser.error("Indica una reserva válida, un umbral de parada de al menos 1500 MiB y un tiempo positivo.")
    lower_priority()
    languages = tuple(dict.fromkeys(args.languages))
    return evaluate(languages, args.reserve_mib, args.stop_ram_mib, args.context_tokens, args.max_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
