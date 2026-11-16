"""
FLOW — trazas foraneas: ExecutionTrace producidos FUERA de la VM FLOW.

Un trace foraneo (p.ej. el que escribe REA con `export_flow_trace`) usa el
mismo documento {metadata, ticks, events} y los mismos tipos de evento
semanticos, asi que todos los renderers lo dibujan sin cambios. Lo que NO se
puede hacer con el es `replay`: no hay programa FLOW que re-ejecutar.

Contrato de un trace foraneo:
  metadata.engine        != "FLOW"  (quien produjo la ejecucion)
  metadata.source        objeto con `producer` y la identidad del artefacto
                         (`artifact.sha256`), para que la vista nunca pierda
                         de donde vino la evidencia
  metadata.config.image_size  [w, h] enteros positivos (la arena a dibujar)
  events                 solo tipos semanticos conocidos, con su payload
                         completo y coordenadas dentro de la arena

Este modulo valida; no corrige ni rellena nada (NO GUESSING).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

FLOW_ENGINE = "FLOW"

# Payload minimo por tipo semantico: lo que los renderers leen sin defaults.
# Debe cubrir exactamente flow.render.spec.KNOWN_EVENT_TYPES (test lo fija).
REQUIRED_PAYLOAD: dict[str, tuple[str, ...]] = {
    "PARTICLE_SPAWN": ("x", "y"),
    "PARTICLE_DEATH": ("x", "y"),
    "PARTICLE_MOVE": ("x_from", "y_from", "x_to", "y_to"),
    "PARTICLE_TURN": (),
    "STATE_CHANGE": ("from", "to"),
    "INSTRUCTION_EXECUTED": ("mnemonic",),
    "FIELD_WRITE": ("x", "y", "value"),
    "PARTICLE_TRACE": ("x", "y", "value"),
}

_COORDINATES = (("x", "y"), ("x_from", "y_from"), ("x_to", "y_to"))


@dataclass
class TraceCheck:
    """Resultado de validar un trace: errores bloquean, avisos no."""

    engine: str
    foreign: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    source: dict[str, Any] | None = None

    @property
    def ok(self) -> bool:
        return not self.errors


def load_trace(trace: Any) -> dict:
    """dict | ruta | ExecutionTrace -> dict (misma regla que los renderers)."""
    if isinstance(trace, dict):
        return trace
    if isinstance(trace, (str, Path)):
        with open(trace, encoding="utf-8") as f:
            return json.load(f)
    if hasattr(trace, "to_dict"):
        return trace.to_dict()
    raise TypeError(f"unsupported trace type: {type(trace)!r}")


def engine_of(trace: Any) -> str:
    """Motor que produjo el trace; los traces sin `engine` son FLOW (legacy)."""
    meta = load_trace(trace).get("metadata", {})
    engine = meta.get("engine") if isinstance(meta, dict) else None
    return engine if isinstance(engine, str) and engine else FLOW_ENGINE


def is_foreign(trace: Any) -> bool:
    return engine_of(trace) != FLOW_ENGINE


def _arena(meta: dict) -> tuple[int, int] | None:
    size = (meta.get("config") or {}).get("image_size")
    if (isinstance(size, (list, tuple)) and len(size) == 2
            and all(isinstance(v, int) and not isinstance(v, bool) and v > 0
                    for v in size)):
        return int(size[0]), int(size[1])
    return None


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_event(i: int, ev: Any, foreign: bool, arena: tuple[int, int] | None,
                 check: TraceCheck) -> None:
    where = f"events[{i}]"
    if not isinstance(ev, dict):
        check.errors.append(f"{where}: no es un objeto")
        return
    typ = ev.get("type")
    if not isinstance(typ, str):
        check.errors.append(f"{where}: falta `type`")
        return
    if not isinstance(ev.get("tick"), int):
        check.errors.append(f"{where}: `tick` debe ser entero")
    payload = ev.get("payload", {})
    if not isinstance(payload, dict):
        check.errors.append(f"{where} ({typ}): `payload` debe ser objeto")
        return
    required = REQUIRED_PAYLOAD.get(typ)
    if required is None:
        msg = f"{where}: tipo de evento desconocido {typ!r}"
        (check.errors if foreign else check.warnings).append(msg)
        return
    missing = [k for k in required if k not in payload]
    if missing:
        check.errors.append(f"{where} ({typ}): payload sin {missing}")
        return
    if not foreign or arena is None:
        return
    w, h = arena
    for xk, yk in _COORDINATES:
        if xk not in payload:
            continue
        x, y = payload[xk], payload.get(yk)
        if not (isinstance(x, (int, float)) and isinstance(y, (int, float))
                and _is_number(x) and _is_number(y)):
            check.errors.append(f"{where} ({typ}): {xk}/{yk} no numericos")
        elif not (0 <= x < w and 0 <= y < h):
            check.errors.append(
                f"{where} ({typ}): ({xk},{yk})=({x},{y}) fuera de la arena {w}x{h}")


def validate_trace(trace: Any) -> TraceCheck:
    """Valida estructura comun + contrato foraneo. Nunca modifica el trace."""
    d = load_trace(trace)
    meta = d.get("metadata")
    engine = engine_of(d) if isinstance(meta, dict) else FLOW_ENGINE
    check = TraceCheck(engine=engine, foreign=engine != FLOW_ENGINE)

    for key in ("metadata", "ticks", "events"):
        if key not in d:
            check.errors.append(f"falta {key} en trace")
    if check.errors:
        return check
    if not isinstance(meta, dict):
        check.errors.append("metadata debe ser objeto")
        return check
    if not isinstance(d["ticks"], list) or not isinstance(d["events"], list):
        check.errors.append("ticks y events deben ser listas")
        return check

    arena = _arena(meta)
    if check.foreign:
        source = meta.get("source")
        if not isinstance(source, dict):
            check.errors.append("trace foraneo sin metadata.source")
        else:
            check.source = source
            if not isinstance(source.get("producer"), str):
                check.errors.append("metadata.source.producer debe ser texto")
            artifact = source.get("artifact")
            if not (isinstance(artifact, dict)
                    and isinstance(artifact.get("sha256"), str)):
                check.errors.append(
                    "metadata.source.artifact.sha256 es obligatorio en un trace foraneo")
        if arena is None:
            check.errors.append(
                "trace foraneo sin metadata.config.image_size [w, h] enteros positivos")
    for key in ("engine_version", "program_sha256", "seed"):
        if key not in meta:
            check.warnings.append(f"metadata falta {key}")

    last_tick = None
    for i, ev in enumerate(d["events"]):
        tick = ev.get("tick") if isinstance(ev, dict) else None
        if isinstance(tick, int):
            if last_tick is not None and tick < last_tick:
                check.errors.append(
                    f"eventos fuera de orden en events[{i}]: tick {tick} < {last_tick}")
            last_tick = tick
        _check_event(i, ev, check.foreign, arena, check)
    return check


def describe_source(check: TraceCheck) -> str:
    """Una linea legible con el origen de un trace foraneo."""
    if not check.foreign:
        return "engine=FLOW"
    src = check.source or {}
    artifact = src.get("artifact") or {}
    sha = artifact.get("sha256") or "?"
    parts = [f"engine={check.engine}", f"producer={src.get('producer', '?')}"]
    if src.get("tool"):
        parts.append(f"tool={src['tool']}")
    if src.get("kind"):
        parts.append(f"kind={src['kind']}")
    parts.append(f"artifact_sha256={sha[:12]}")
    return " ".join(parts)
