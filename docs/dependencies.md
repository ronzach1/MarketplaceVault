# Dependencies

Dependencies are installed from the public Python package index. The source tree does not vendor dependencies, marketplace API specifications, or commercial datasets.

| Dependency | Role | Upstream |
| --- | --- | --- |
| cryptography | AES-GCM and HKDF | [Project and license notices](https://github.com/pyca/cryptography) |
| pytest | Regression tests | [Project and license notices](https://github.com/pytest-dev/pytest) |
| CPython, SQLite, Tk | Standard runtime, storage, and optional desktop toolkit | [CPython](https://docs.python.org/3/license.html), [SQLite](https://www.sqlite.org/copyright.html), [Tcl/Tk](https://www.tcl-lang.org/software/tcltk/license.html) |
| GitHub Actions checkout and setup-python | CI only | [checkout](https://github.com/actions/checkout), [setup-python](https://github.com/actions/setup-python) |

The requirements files pin the project’s direct Python dependencies. Pip resolves their transitive dependencies for the interpreter and platform. Any distribution that bundles Python, wheels, or a desktop executable will need its own dependency and notice review.
