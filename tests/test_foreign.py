"""Trazas foraneas (p.ej. REA export_flow_trace): validar, dibujar, no replay."""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from flow.render.profiles import _build_frame_plan, render_profile
from flow.render.spec import KNOWN_EVENT_TYPES, PROFILES, RenderSpec
from flow.runtime import flow_trace
from flow.runtime.foreign import REQUIRED_PAYLOAD, is_foreign, validate_trace

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "rea_hello_malbolge.flow-trace.json"
FIXTURE_SHA256 = "027aafc8049d5c6b8fc67137833f1cc1dfdc70bbdf62635ff67393417a4d0682"


def _rea() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "flow.cli.flow_cli", *args],
                          capture_output=True, text=True, cwd=ROOT, check=False)


def test_fixture_is_the_documented_rea_output():
    assert hashlib.sha256(FIXTURE.read_bytes()).hexdigest() == FIXTURE_SHA256


def test_required_payload_covers_exactly_the_semantic_event_types():
    assert set(REQUIRED_PAYLOAD) == set(KNOWN_EVENT_TYPES)


def test_rea_trace_is_a_valid_foreign_trace():
    d = _rea()
    check = validate_trace(d)
    assert check.ok, check.errors
    assert check.foreign and is_foreign(d)
    assert check.engine == "REA"
    assert check.source["producer"] == "rea"
    assert check.source["output_text"] == "Hello, world."
    assert len(d["ticks"]) == 48


def test_native_flow_traces_stay_native_and_valid():
    tr = flow_trace.run_program(ROOT / "examples" / "vortex.png", seed=7)
    check = validate_trace(tr)
    assert check.ok, check.errors
    assert not check.foreign and not is_foreign(tr)


@pytest.mark.parametrize("mutate, needle", [
    (lambda d: d["metadata"].pop("source"), "metadata.source"),
    (lambda d: d["metadata"]["source"]["artifact"].pop("sha256"), "artifact.sha256"),
    (lambda d: d["metadata"]["config"].pop("image_size"), "image_size"),
    (lambda d: d["events"].append(
        {"tick": 99, "pid": 0, "type": "SYSCALL", "payload": {}}), "desconocido"),
    (lambda d: next(e for e in d["events"] if e["type"] == "FIELD_WRITE")
        ["payload"].pop("x"), "payload sin"),
    (lambda d: d["events"].append(
        {"tick": 99, "pid": -1, "type": "FIELD_WRITE",
         "payload": {"x": 999, "y": 0, "value": 1}}), "fuera de la arena"),
    (lambda d: d["events"].insert(
        len(d["events"]) - 1, {"tick": 0, "pid": 0, "type": "INSTRUCTION_EXECUTED",
                               "payload": {"mnemonic": "NOP"}}), "fuera de orden"),
])
def test_foreign_contract_violations_fail_closed(mutate, needle):
    d = copy.deepcopy(_rea())
    assert validate_trace(d).ok
    mutate(d)
    check = validate_trace(d)
    assert not check.ok
    assert any(needle in e for e in check.errors), check.errors


@pytest.mark.parametrize("profile", [p for p in PROFILES if p != "story"])
def test_every_profile_renders_the_rea_trace(tmp_path, profile):
    spec = RenderSpec.default(profile, scale=4, max_frames=30)
    out = render_profile(_rea(), tmp_path / f"{profile}.gif", spec)
    with Image.open(out) as im:
        assert im.n_frames >= 1


def test_rendering_is_byte_deterministic_for_foreign_traces(tmp_path):
    spec = RenderSpec.default("heatmap", scale=4, max_frames=30)
    a = render_profile(_rea(), tmp_path / "a.gif", spec).read_bytes()
    b = render_profile(_rea(), tmp_path / "b.gif", spec).read_bytes()
    assert a == b


def test_log_heat_scale_is_opt_in_and_changes_only_the_heatmap(tmp_path):
    assert RenderSpec.default("heatmap").heat_scale == "linear"
    with pytest.raises(ValueError):
        RenderSpec.default("heatmap", heat_scale="cubic")
    lin = render_profile(_rea(), tmp_path / "lin.gif",
                         RenderSpec.default("heatmap", scale=4, max_frames=10))
    log = render_profile(_rea(), tmp_path / "log.gif",
                         RenderSpec.default("heatmap", scale=4, max_frames=10,
                                            heat_scale="log"))
    assert lin.read_bytes() != log.read_bytes()


def test_frame_plan_honours_max_frames_for_long_traces():
    spec = RenderSpec.default("trails", max_frames=10)
    ticks = list(range(1000))
    plan = _build_frame_plan(ticks, spec)
    assert len(plan) == 10
    assert plan[0] == (0, 0.0) and plan[-1] == (999, 0.0)
    assert [ti for ti, _ in plan] == sorted(ti for ti, _ in plan)


def test_frame_plan_unchanged_when_ticks_fit():
    spec = RenderSpec.default("trails", max_frames=220, interpolate=6)
    plan = _build_frame_plan(list(range(9)), spec)
    assert len(plan) == 8 * 6 + 1


def test_cli_validate_reports_the_foreign_source():
    r = _cli("validate", str(FIXTURE))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "foraneo" in r.stdout and "producer=rea" in r.stdout


def test_cli_validate_rejects_a_broken_foreign_trace(tmp_path):
    d = _rea()
    d["metadata"].pop("source")
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(d), encoding="utf-8")
    r = _cli("validate", str(bad))
    assert r.returncode == 1
    assert "FAIL" in r.stdout


def test_cli_replay_denies_foreign_traces():
    r = _cli("replay", str(ROOT / "examples" / "vortex.png"), "--trace", str(FIXTURE))
    assert r.returncode == 2
    assert "DENY" in r.stderr and "foraneo" in r.stderr


def test_cli_render_draws_a_foreign_trace(tmp_path):
    out = tmp_path / "heat"
    r = _cli("render", str(FIXTURE), "--profile", "heatmap", "--scale", "4",
             "--max-frames", "20", "--output", str(out))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "producer=rea" in r.stdout
    assert (tmp_path / "heat.gif").exists()


def test_cli_session_render_runs(tmp_path):
    # Regression: the CLI passed `layout=` to render_session_gif, which has
    # no such parameter, so `--format session` always crashed.
    r = _cli("render", str(ROOT / "examples" / "session_trace.json"),
             "--format", "session", "--output", str(tmp_path / "s"))
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "s.gif").exists()


def test_cli_render_denies_an_invalid_foreign_trace(tmp_path):
    d = _rea()
    d["events"].append({"tick": 99, "pid": -1, "type": "FIELD_WRITE",
                        "payload": {"x": 999, "y": 0, "value": 1}})
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(d), encoding="utf-8")
    r = _cli("render", str(bad), "--profile", "heatmap", "--output", str(tmp_path / "x"))
    assert r.returncode == 2
    assert not (tmp_path / "x.gif").exists()
