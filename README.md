# MolBridge

**A self-hosted molecular computing service for interactive structure editing, protein modeling and molecular simulation.**

[简体中文](README.zh-CN.md) · [Editing guide](docs/editing.md) · [Deployment](docs/deploy.md) · [API & MCP](docs/api.md) · [Validation](docs/development.md) · [Design decisions](docs/research.md)

MolBridge makes [TMOL](https://github.com/RosettaCommons/tmol) and [OpenMM](https://github.com/openmm/openmm) available over a private network. Run the native computing engines on a Linux server; use Python, PyMOL, Mol* or an MCP-compatible agent from other machines without installing the engines locally.

**Status: v0.4.0 · early research software.** Native CPU workflows and local HTTP/MCP integration have been tested. CUDA deployment is configurable but has not yet been validated on physical GPUs.

New in 0.4.0 — [CPU Compose deployment](docs/deploy.md#compose), passive MD measurements, solute frame extraction, optional minimization traces and TMOL group scores. See [release notes](docs/v0.4.md).

## MolBridge Studio

[Studio](docs/studio.md) is an optional, self-hosted Mol* workbench in this repository. Open text PDB or mmCIF in native Mol*, right-click a residue for TMOL actions, and compare or export revisions. The previous interface remains available at `/studio/?legacy` for OpenMM workflows. The interface and deployment guide are in Chinese.

After installing Core, run `npm --prefix studio ci` and `npm --prefix studio run build` with Node 24. Set `MOLBRIDGE_STUDIO_DIR="$PWD/studio/dist"` before starting `molbridge` with its normal token, then open [Studio](http://127.0.0.1:8787/studio/). Leave this variable unset for headless Core. The optional Compose override is `compose.studio.yaml`.

## Why MolBridge?

- **Interactive modeling:** mutate residues, repack neighboring side chains, edit torsion angles and optimize selected regions.
- **Cross-engine workflows:** reuse a TMOL-edited structure in OpenMM, keep original and resulting coordinates, and navigate editing history.
- **Remote computation:** a shared job queue, reusable workers, configurable CPU/GPU devices, progress reporting, cancellation and verified artifact downloads.
- **Multiple clients:** REST, Python SDK, native Streamable HTTP MCP and a local stdio adapter. Example integrations for PyMOL and Mol* are included.

```mermaid
flowchart TD
    A[Python / PyMOL / Mol*] --> B[REST API]
    C[AI agent] --> D[MCP Streamable HTTP]
    D --> B
    B --> E[Job queue and artifact store]
    E --> F[Reusable workers]
    F --> G[TMOL]
    F --> H[OpenMM]
    E --> I[Structures, energies, trajectories and checkpoints]
```

## Capabilities

| Engine / operation | What it does |
| --- | --- |
| `tmol.score` | beta2016 total score, weighted terms, optional residue/pair decomposition and Cartesian gradients |
| `tmol.batch_score` | Batched scoring of structures with size-aware grouping |
| `tmol.edit` | Single/multiple specified substitutions, local rotamer packing, optional neighboring shell and chi optimization |
| `tmol.minimize` | Cartesian or side-chain torsional minimization, optional residue selection |
| `tmol.relax` | Native FastRelax |
| `openmm.edit` | Component selection, missing heavy-atom repair, position/torsion edits and chain translation |
| `openmm.energy` | Potential energy, optional atomic forces and Force-group components |
| `openmm.minimize` | Global or selected-region optimization, optional positional and geometric restraints |
| `openmm.md` | Langevin dynamics, vacuum/implicit solvent or TIP3P/PME, optional pressure control; trajectories and observables |
| `openmm.resume` | Continue a completed MD segment from its checkpoint |
| `openmm.frame` | Extract an unboxed solute PDB from a zero-based trajectory frame |

Structure inspection, geometry measurements, job references, undo/redo in the SDK editor, and artifact hashes support reproducible workflows. See the [API reference](docs/api.md) for parameters and limits; the [editing guide](docs/editing.md) explains the scientific meaning of selections and restraints.

## Quick start (CPU)

Tested on Linux x86-64, Python 3.12, TMOL 1.1.0 and OpenMM 8.6.1. Install [uv](https://docs.astral.sh/uv/) first.

```bash
git clone https://github.com/2333sky/MolBridge.git
cd MolBridge
uv venv --python 3.12
source .venv/bin/activate
uv pip install --torch-backend cpu -c constraints-cpu.txt '.[server,openmm,tmol,mcp]'
umask 077
export MOLBRIDGE_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
export MOLBRIDGE_MCP=1
molbridge
```

The server listens on `127.0.0.1:8787` by default. Keep this process running. In another terminal, activate the same environment and set the same token securely.

```bash
export MOLBRIDGE_URL=http://127.0.0.1:8787
curl -fsS "$MOLBRIDGE_URL/health"
python examples/check_devices.py
python examples/research.py
```

The device check submits real computations to both engines. The research example uses 1CRN and 1UBQ and saves verified artifacts in `runs/<job_id>/`. Interactive API documentation is available at [localhost:8787/docs](http://127.0.0.1:8787/docs).

For remote or GPU deployment, follow the [deployment guide](docs/deploy.md). Install compatible native CUDA packages in a separate environment; then configure `OPENMM_PLATFORM=CUDA` and `TMOL_DEVICE=cuda` and run `python examples/check_devices.py --require-gpu` from the client. A CPU-only installation does not become GPU-enabled merely by changing environment variables.

## Python: mutate and refine a protein

On the client machine, the base package is sufficient (Python 3.12+):

```bash
pip install git+https://github.com/2333sky/MolBridge.git
```

Set `MOLBRIDGE_URL` to your server's base URL and `MOLBRIDGE_TOKEN` to its token. This example uses the included 1UBQ structure; change the input path and residue IDs for your own structure.

```python
from pathlib import Path
from molbridge.client import Client, Editor

with Client() as client:
    editor = Editor(client, Path("tests/data/1UBQ.pdb").read_text())
    mutant = editor.apply(
        "tmol.edit",
        replacements=[dict(residue="A:6", expected="LYS", identity="SER")],
        shell_angstrom=3,
        chi_iterations=8,
    )
    refined = editor.apply(
        "openmm.minimize",
        movable_residues=["A:5", "A:6", "A:7"],
        solvent="gbn2",
        max_iterations=100,
    )
    client.download(refined["id"], "final.pdb", "refined.pdb")
    editor.undo()
    editor.redo()
```

The two engines use different energy models; the TMOL score is not an OpenMM energy or a mutation free energy.

## Connect other tools

| Client | Integration |
| --- | --- |
| REST | Bearer-authenticated `/v1/jobs`, `/v1/geometry`, artifact endpoints and OpenAPI |
| MCP | Enable `MOLBRIDGE_MCP=1`; connect to `/mcp` using Streamable HTTP and the Bearer token. For remote hosts, configure `MOLBRIDGE_MCP_HOSTS`. The stdio adapter remains available. |
| PyMOL | Run [examples/pymol_editor.py](examples/pymol_editor.py); use `mb_start`, `mb_replace`, `mb_repack`, `mb_minimize`, `mb_poll` and undo/redo commands. |
| Mol* | Import [examples/molstar.mjs](examples/molstar.mjs) into an existing application; use a same-origin authenticated proxy. |
| Python | `molbridge.client.Client` and `Editor`; no native calculation libraries required on clients. |

The sample viewer integrations remain available independently of Studio. See [editing examples](docs/editing.md). For LAN access, prefer SSH forwarding or a TLS reverse proxy; do not expose a shared token or private structures over an untrusted network.

## Validation and limitations

Validation includes native scoring and finite-difference gradients, residue substitutions, fixed-region optimization, short explicit-solvent MD with checkpoint continuation, DNA parameterization, and a preparameterized protein–ligand example. Headless PyMOL and Mol* parser round trips and local Streamable HTTP MCP were exercised.

- Single-structure TMOL accepts single-model PDB and text mmCIF. OpenMM and batch scoring require PDB. Arbitrary ligand parameterization is unsupported.
- Nonstandard chemistry, metal coordination and covalent ligands require method-specific validation. The heme example tests component extraction, not metal-center energetics.
- Preparameterized nonperiodic Amber complexes require an administrator-approved topology matching the input atoms and bonds.
- Short simulations validate the workflow, not equilibration or physical prediction accuracy.
- CUDA hardware, multi-host TLS deployments, hardware-accelerated desktop rendering and production-scale load have not been validated.
- Shared-token access is intended for a trusted research group, not a multi-tenant public service. Review retention, resource limits and network security before deployment.

For reproduction instructions and numerical checks, see [validation records](docs/development.md).

## Development

```bash
uv pip install --torch-backend cpu -c constraints-cpu.txt -e '.[server,openmm,tmol,mcp,test]'
pytest -q
ruff check .
ruff format --check .
node tests/viewer.mjs
```

The Node test requires Node 18+. See [development](docs/development.md) for optional native/viewer integration tests and how to add an engine. Upstream engines remain responsible for the underlying scientific methods.

## Documentation

- [Deployment and GPU checks (中文)](docs/deploy.md)
- [REST, MCP and client API (中文)](docs/api.md)
- [Interactive editing examples (中文)](docs/editing.md)
- [Validation and extension guide (中文)](docs/development.md)
- [Related projects and architecture decisions (中文)](docs/research.md)

MolBridge code is released under the [MIT License](LICENSE). Dependencies retain their own licenses. See [test structures](tests/data/README.md) for PDB provenance and citation details.
