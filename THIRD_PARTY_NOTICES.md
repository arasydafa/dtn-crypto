# Third-Party Notices

dtn-crypto is proprietary software (see [LICENSE](LICENSE)). It builds on the open-source components and public datasets listed here, each of which stays under its own licence. None of them is redistributed in this repository except `@omega-os/ui`, which is the author's own MIT-licensed package, vendored as a tarball (`frontend/vendor/`, with its LICENSE inside).

Versions are those in the lock files (`uv.lock`, `frontend/package-lock.json`) at the time of writing; transitive dependencies are not listed and carry their own licences.

## Python (installed from PyPI)

| Package | Use | Licence |
|---|---|---|
| [cryptography](https://github.com/pyca/cryptography) | RSA, AES-GCM, HKDF, signatures | Apache-2.0 OR BSD-3-Clause |
| [py_ecc](https://github.com/ethereum/py_ecc) | pairing arithmetic for the real CP-ABE backend (optional extra `abe`) | MIT |
| [FastAPI](https://github.com/fastapi/fastapi) | simulator API (extra `simulator`) | MIT |
| [Uvicorn](https://github.com/encode/uvicorn) | ASGI server (extra `simulator`) | BSD-3-Clause |
| [Pydantic](https://github.com/pydantic/pydantic) | request validation (extra `simulator`) | MIT |

Development tools (pytest, ruff, httpx, MkDocs and its plugins) are used for testing and documentation only and are not part of the library.

## Web dashboard (installed from npm)

| Package | Use | Licence |
|---|---|---|
| [React](https://github.com/facebook/react) and react-dom 19 | UI | MIT |
| [d3](https://github.com/d3/d3) 7 | network graph | ISC |
| [Chart.js](https://github.com/chartjs/Chart.js) 4, react-chartjs-2 | charts | MIT |
| [lucide-react](https://github.com/lucide-icons/lucide) | icons | ISC |
| `@omega-os/ui` 1.2.1 | UI components (author's own package, vendored) | MIT |
| Vite, Vitest, Tailwind CSS, PostCSS, Autoprefixer, ESLint and plugins | build, test, lint | MIT |
| [TypeScript](https://github.com/microsoft/TypeScript) | type checking | Apache-2.0 |

## Data and publications

* **Contact traces** are produced by the [SocioPatterns](https://www.sociopatterns.org) collaboration and distributed under Creative Commons licences for non-commercial use with attribution. They are not stored in this repository; `scripts/fetch_real_traces.py` downloads them into the git-ignored `data/` folder. If you publish results obtained with them, cite the papers listed in [docs/references.md](docs/references.md) and acknowledge SocioPatterns.
* **Algorithms** (Epidemic, PRoPHET, Spray-and-Wait, Bethencourt-Sahai-Waters CP-ABE) follow their published descriptions; see [docs/references.md](docs/references.md).

## If you build, deploy or distribute this project

The "all rights reserved" notice in [LICENSE](LICENSE) covers only this project's own code. Each component above keeps its own licence, and none of them is affected by it.

Those licences (MIT, ISC, BSD-3-Clause, Apache-2.0) let you use and ship the components, on the condition that their copyright and licence notices stay with every copy you distribute. Reading the source on GitHub or installing from the registries needs nothing extra. Two situations need care:

* **A Docker image or a hosted web dashboard.** The image contains the Python packages, and the served JavaScript bundle contains React, d3, Chart.js and others. Keep their licence texts available with it (for example as a `licenses.txt` generated from the lock files, or served next to the bundle).
* **Apache-2.0 components** (`TypeScript` as a dev tool is not shipped; `cryptography` is dual-licensed Apache-2.0 OR BSD-3-Clause, so the BSD terms can be followed instead). If a component you ship carries a `NOTICE` file, reproduce it.

The datasets are different: their terms (attribution, non-commercial) apply to anything you publish that uses them, not only to copies of the files.

