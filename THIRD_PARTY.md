# Third-party technologies

CausalTwin is licensed **GPL-3.0-or-later**; the full text is in [`LICENSE`](LICENSE).
It imports `tigramite`, which is GPL-3.0-or-later, so the combined work must be
distributed under the GPL. The hackathon submission discloses the libraries below.

Versions are the ones in `uv.lock`. "Imported" means a direct `import` in
`core/`, `app/`, `sim/`, `tests/` or `scripts/` — not merely installed.

## Direct dependencies

| Package | Version | Licence | Used by | Imported |
|---|---|---|---|---|
| tigramite | 5.2.10.1 | GPL-3.0-or-later | `core/discover.py` (PCMCI+, LPCMCI) | yes |
| joblib | 1.6.0 | BSD-3-Clause | `tigramite.pcmci_base` imports it at module level; tigramite's metadata omits it, so it is declared here or a clean install fails | indirect |
| numpy | 2.5.5 | BSD-3-Clause | `core/`, `app/`, `sim/`, `tests/` | yes |
| fastapi | 0.165.0 | MIT | `app/api.py` | yes |
| pydantic | 2.14.4 | MIT | `app/api.py` | yes |
| uvicorn | 0.55.0 | BSD-3-Clause | server command, `uv run uvicorn app.api:app` | no (CLI only) |
| pytest | 9.2.0 | MIT | `tests/`, dev group | yes |
| httpx | 0.29.0 | BSD-3-Clause | `fastapi.testclient` in `tests/test_api.py`, dev group | indirect |

## Transitive dependencies

| Package | Version | Licence | Pulled in by |
|---|---|---|---|
| scipy | 1.18.1 | BSD-3-Clause | tigramite (ParCorr) |
| six | 1.17.0 | MIT | tigramite |
| cloudpickle | 3.1.3 | BSD-3-Clause | joblib |
| annotated-doc | 0.0.7 | MIT | fastapi |
| annotated-types | 0.8.0 | MIT | pydantic |
| anyio | 4.16.0 | MIT | fastapi / starlette |
| certifi | 2026.11.20 | MPL-2.0 | httpx |
| click | 8.5.1 | BSD-3-Clause | uvicorn |
| colorama | 0.4.6 | BSD-3-Clause | click (Windows) |
| h11 | 0.16.0 | MIT | uvicorn / httpcore |
| httpcore | 1.0.9 | BSD-3-Clause | httpx |
| idna | 3.20 | BSD-3-Clause | anyio / httpx |
| iniconfig | 2.3.1 | MIT | pytest |
| opentelemetry-api | 1.45.3 | Apache-2.0 | fastapi |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | pytest |
| pluggy | 1.7.0 | MIT | pytest |
| pydantic-core | 2.50.5 | MIT | pydantic |
| pygments | 2.21.0 | BSD-2-Clause | pytest |
| starlette | 1.10.0 | BSD-3-Clause | fastapi |
| typing-extensions | 4.16.0 | PSF-2.0 | fastapi / pydantic |
| typing-inspection | 0.4.5 | MIT | pydantic |

## Installed in the old `.venv` but not used

The pre-packaging environment also contains `dowhy` 0.12 (MIT), `causal-learn`
0.1.4.8 (MIT), `pandas` 3.1.2 (BSD-3-Clause), `scikit-learn` 1.9.1
(BSD-3-Clause), `matplotlib`, `numba`, `statsmodels`, `cvxpy` and their
dependencies. Grepping every import in `core/`, `app/`, `sim/`, `tests/` and
`scripts/` finds no use of any of them, so none is declared in `pyproject.toml`
and none appears in `uv.lock`.

`dowhy` is the notable one: the SPEC originally made it a binding decision for
effect estimation, but `core/estimate.py` was never written. That step was
dropped in favour of applying the intervention to the plant and comparing
realised with predicted risk — see `SPEC.md` §2.1.
