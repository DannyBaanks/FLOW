#!/usr/bin/env python3
"""
CLI FLOW — comandos deterministas sobre el runtime real.
Subcomandos:
  run       -> ejecuta y guarda trace.json (+ outputs legacy)
  replay    -> re-ejecuta mismo programa+seed+config y verifica igualdad
  trace-diff -> compara dos trace.json (proyeccion semantica)
  validate  -> valida schema de trace (FLOW o foraneo, p.ej. REA)
  render    -> dibuja un trace (M2/M3); acepta traces foraneos validos
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import flow.core as flow_core
from flow.runtime import flow_trace, foreign

ENGINE_VERSION = "flow-0.1+cli-1"


def _load_trace(path: Path) -> flow_trace.ExecutionTrace:
    data = json.loads(path.read_text(encoding="utf-8"))
    return flow_trace.ExecutionTrace(metadata=data.get("metadata", {}),
                                      ticks=data.get("ticks", []),
                                      events=data.get("events", []))


def _save_outputs(vm: flow_core.FlowVM, out_prefix: str):
    vm.save_output(out_prefix)
    vm.save_log(f"{out_prefix}.csv")


def cmd_run(args: argparse.Namespace) -> int:
    from flow import FlowConfig, FlowVM  # lazy import

    config = FlowConfig(max_ticks=args.max_ticks)
    seed = args.seed
    vm = FlowVM(args.image, FlowConfig(max_ticks=args.max_ticks, seed=seed))
    trace = flow_trace.run_program(args.image, seed=seed)
    trace.save(args.trace)
    print(f"Trace -> {args.trace}")

    # outputs legacy (field B + trace + csv) opcional
    if args.output:
        # need to re-run with outputs or capture from VM; easier: run VM directly
        vm2 = FlowVM(args.image, FlowConfig(max_ticks=args.max_ticks, seed=seed))
        vm2.run()
        vm2.save_output(args.output)
        vm2.save_log(f"{args.output}.csv")
        print(f"Salida legacy -> {args.output}_b.png, {args.output}.csv")

    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    """Re-ejecuta el mismo programa con misma seed+config y verifica trace."""
    # extraer metadata del trace original para comparar config exacta
    with open(args.trace, encoding="utf-8") as f:
        orig = json.load(f)
    if foreign.is_foreign(orig):
        check = foreign.validate_trace(orig)
        print(f"DENY: trace foraneo ({foreign.describe_source(check)}): "
              "no hay programa FLOW que re-ejecutar; reproducelo con la "
              "herramienta que lo produjo", file=sys.stderr)
        return 2
    seed = orig.get("metadata", {}).get("seed")
    if seed is None and args.seed is not None:
        seed = args.seed
    cfg = flow_core.FlowConfig(max_ticks=orig.get("metadata", {}).get("config", {}).get("max_ticks", 10000),
                               dt=orig.get("metadata", {}).get("config", {}).get("dt", 1.0),
                               damping=orig.get("metadata", {}).get("config", {}).get("damping", 0.9),
                               field_gain=orig.get("metadata", {}).get("config", {}).get("field_gain", 0.1),
                               trace_enabled=orig.get("metadata", {}).get("config", {}).get("trace_enabled", True),
                               seed=seed)

    trace2 = flow_trace.run_program(args.image, config=flow_core.FlowConfig(
        max_ticks=cfg.max_ticks, dt=cfg.dt, damping=cfg.damping,
        field_gain=cfg.field_gain, trace_enabled=cfg.trace_enabled, seed=seed))
    trace2.save(args.output_trace if args.output_trace else args.trace + ".replay.json")

    # cargar trace original para diff
    with open(args.trace, encoding="utf-8") as f:
        trace_orig_data = json.load(f)
    diff = flow_trace.trace_diff(trace_orig_data, trace2)
    if diff["verdict"] == "identical":
        print("REPLAY OK — trace idéntico al original")
        return 0
    else:
        print(f"REPLAY DIFERENTE — {json.dumps(diff, indent=2)}")
        return 1


def cmd_diff(args: argparse.Namespace) -> int:
    diff = flow_trace.trace_diff(args.trace_a, args.trace_b)
    print(json.dumps(diff, indent=2, ensure_ascii=False))
    return 0 if diff.get("verdict") == "identical" else 1


def cmd_validate(args: argparse.Namespace) -> int:
    with open(args.trace, encoding="utf-8") as f:
        data = json.load(f)
    check = foreign.validate_trace(data)
    for w in check.warnings:
        print(f"WARN: {w}")
    if not check.ok:
        for e in check.errors[:20]:
            print(f"FAIL: {e}")
        if len(check.errors) > 20:
            print(f"FAIL: ... {len(check.errors) - 20} errores mas")
        return 1
    events = data.get("events", [])
    kind = f"foraneo, {foreign.describe_source(check)}" if check.foreign else "FLOW"
    print(f"OK: trace valido ({kind}) — {len(events)} eventos, "
          f"{len(data.get('ticks', []))} ticks")
    return 0


def cmd_paint(args: argparse.Namespace) -> int:
    from flow.paint import run_paint_program  # lazy import
    try:
        source = Path(args.program).read_text(encoding='utf-8')
    except OSError as e:
        print(f"ERROR: no se lee {args.program}: {e}", file=sys.stderr)
        return 1
    base = None
    if args.base:
        try:
            base = Path(args.base).read_bytes()
        except OSError as e:
            print(f"ERROR: no se lee base {args.base}: {e}", file=sys.stderr)
            return 1
    r = run_paint_program(source, base)
    if not r.ok:
        # DENY: falta del programa, nada a medias, nada escrito.
        print(r.error, file=sys.stderr)
        return 2
    out = args.output or r.save_hint
    if not out:
        print("ERROR: sin SAVE en el programa y sin --output: nada que emitir", file=sys.stderr)
        return 1
    try:
        Path(out).write_bytes(r.png_bytes or b'')
    except OSError as e:
        print(f"ERROR: no se escribe {out}: {e}", file=sys.stderr)
        return 1
    if args.trace_out:
        try:
            Path(args.trace_out).write_text(
                json.dumps({'width': r.width, 'height': r.height, 'trace': r.trace},
                           ensure_ascii=False, indent=2),
                encoding='utf-8')
        except OSError as e:
            print(f"ERROR: no se escribe trace {args.trace_out}: {e}", file=sys.stderr)
            return 1
    print(f"PNG -> {out} ({r.width}x{r.height}, {len(r.trace)} trazos)")
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    """Render image/GIF/session from a trace (M2+M3). Trace-only: never re-runs the VM.

    When --profile is given, uses the multi-projection renderer (FASE 3).
    Otherwise falls back to legacy --format behavior (backward compatible).
    """
    from flow.render import render_gif, render_image, render_session_gif
    from flow.render.spec import RenderSpec
    from flow.render.profiles import render_profile

    # Un trace foraneo se dibuja igual, pero solo si cumple su contrato:
    # nunca se renderiza evidencia ajena incompleta o fuera de la arena.
    data = foreign.load_trace(args.trace)
    if foreign.is_foreign(data):
        check = foreign.validate_trace(data)
        if not check.ok:
            print(f"DENY: trace foraneo invalido ({check.errors[0]}); "
                  "corre `flow validate` para la lista completa", file=sys.stderr)
            return 2
        print(f"Trace foraneo: {foreign.describe_source(check)}")
        args.trace = data

    # ── new: profile-based rendering (FASE 3) ────────────────────
    if args.profile:
        spec: RenderSpec
        if args.spec:
            spec = RenderSpec.load(args.spec)
            if spec.profile != args.profile:
                print(f"WARN: spec profile {spec.profile!r} overrides --profile {args.profile!r}")
        else:
            spec = RenderSpec.default(args.profile)
        # allow CLI overrides
        spec.scale = args.scale
        spec.duration_ms = args.duration
        spec.max_frames = args.max_frames
        if args.heat_scale is not None:
            spec.heat_scale = args.heat_scale
        out = Path(args.output).with_suffix(".gif")
        render_profile(args.trace, out, spec, program_name=args.program)
        print(f"Profile {args.profile} -> {out}")
        return 0

    # ── legacy: format-based rendering (unchanged, backward compat)
    if args.format == "session":
        out = Path(args.output).with_suffix(".gif")
        render_session_gif(
            args.trace,
            out,
            program_name=args.program,
            scale=args.scale,
            max_frames=args.max_frames,
            duration_ms=args.duration,
        )
        print(f"Session GIF -> {out}")
    elif args.format == "gif":
        out = Path(args.output).with_suffix(".gif")
        render_gif(
            args.trace,
            out,
            layout=args.layout,
            scale=args.scale,
            max_frames=args.max_frames,
            duration_ms=args.duration,
        )
        print(f"GIF -> {out}")
    else:
        out = Path(args.output).with_suffix(".png")
        render_image(args.trace, out, layout=args.layout, scale=args.scale)
        print(f"PNG -> {out}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="flow", description="FLOW deterministic runner")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # run
    p_run = sub.add_parser("run", help="Ejecuta programa y guarda trace.json")
    p_run.add_argument("image", help="PNG programa")
    p_run.add_argument("--max-ticks", type=int, default=10000)
    p_run.add_argument("--seed", type=int, default=None, help="Seed determinista para RAND")
    p_run.add_argument("--trace", default="trace.json", help="Archivo trace de salida")
    p_run.add_argument("--output", "-o", help="Prefijo legacy outputs (_b.png, .csv)")
    p_run.set_defaults(func=cmd_run)

    # replay
    p_replay = sub.add_parser("replay", help="Re-ejecuta y verifica igualdad")
    p_replay.add_argument("image", help="PNG programa")
    p_replay.add_argument("--trace", default="trace.json", help="Trace original")
    p_replay.add_argument("--seed", type=int, help="Override seed (si trace no la tiene)")
    p_replay.add_argument("--output-trace", help="Donde guardar trace del replay")
    p_replay.set_defaults(func=cmd_replay)

    # trace-diff
    p_diff = sub.add_parser("trace-diff", help="Compara dos trace.json semanticamente")
    p_diff.add_argument("trace_a")
    p_diff.add_argument("trace_b")
    p_diff.set_defaults(func=cmd_diff)

    # validate
    p_val = sub.add_parser("validate", help="Valida schema de trace.json")
    p_val.add_argument("trace")
    p_val.set_defaults(func=cmd_validate)

    # paint (pincel determinista: programa texto -> PNG)
    p_paint = sub.add_parser("paint", help="Ejecuta programa de pintado y emite PNG")
    p_paint.add_argument("program", help="Archivo .flowpaint")
    p_paint.add_argument("--base", default=None, help="PNG base sobre el que pintar (mismo tamaño que CANVAS)")
    p_paint.add_argument("--output", "-o", default=None, help="PNG de salida (def: SAVE del programa o stdout negado)")
    p_paint.add_argument("--trace-out", default=None, help="Guarda el trace de trazos en JSON")
    p_paint.set_defaults(func=cmd_paint)

    # render (M2 + M3 multi-projection)
    from flow.render.spec import PROFILES
    p_render = sub.add_parser("render",
        help="Renderiza image/gif/session desde un trace (M2) o profile (M3)")
    p_render.add_argument("trace", help="trace.json existente (nunca re-ejecuta la VM)")
    p_render.add_argument("--format", choices=["image", "gif", "session"], default="image",
        help="Legacy format (ignored when --profile is set)")
    p_render.add_argument("--profile", choices=list(PROFILES), default=None,
        help="Multi-projection profile: debug trails heatmap graph orbit story cinematic")
    p_render.add_argument("--spec", default=None,
        help="Path to render-spec.json (required for story, optional for others)")
    p_render.add_argument("--layout", choices=["arena", "split"], default="arena")
    p_render.add_argument("--scale", type=int, default=6)
    p_render.add_argument("--duration", type=int, default=85, help="ms por frame (gif/session)")
    p_render.add_argument("--max-frames", type=int, default=220, help="frames max (gif/session)")
    p_render.add_argument("--heat-scale", choices=["linear", "log"], default=None,
        help="heatmap: mapeo de conteos a color (log para trazas con colas largas, p.ej. REA)")
    p_render.add_argument("--program", default="vortex.png", help="nombre del programa (solo session)")
    p_render.add_argument("--output", "-o", default="flow_render", help="Ruta salida")
    p_render.set_defaults(func=cmd_render)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())