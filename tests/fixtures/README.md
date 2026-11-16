# Fixtures

## `rea_hello_malbolge.flow-trace.json`

Trace foraneo real producido por REA (`export_flow_trace`, proyeccion
`rea-malbolge-flow/1`) para el "Hello, world." clasico de Malbolge
(48 pasos, HALTED, 71 escrituras de memoria).

| Campo | Valor |
|-------|-------|
| Productor | REA fork DannyBaanks/rea, rama `feat/flow-trace-export` sobre `d228c207a` |
| Llamada | `export_flow_trace({source: {kind: "malbolge", path, max_steps: 1000}, projected_steps: 10000, output_path, overwrite: true})` |
| sha256 del programa | `3f98ae21fc3e19978822e693c6a0cdaf74f2ce997b13400c31fe110bf499b25b` |
| sha256 de la salida de REA | `544f6f590a8b606b69f4cf0439f785c2e22c0c9be74dca91ccd71d727aace0b2` (33139 bytes) |
| sha256 de este fixture | `027aafc8049d5c6b8fc67137833f1cc1dfdc70bbdf62635ff67393417a4d0682` (33049 bytes) |

**Unica modificacion:** `metadata.source.artifact.path` (una ruta local del
equipo donde se genero) se sustituyo por `/targets/hello.mal`, la misma
convencion que usan los ejemplos de REA. Todo lo demas (eventos, ticks,
digests, `execution_id`) es la salida de REA sin tocar; por eso el sha256 del
fixture difiere del que REA reporto.
