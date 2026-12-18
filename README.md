# Agent VM

Provision one Ubuntu 26.04 amd64 VM on the Framework. The host manages virtual
hardware, network isolation, the dedicated Android phone and rotating disk
backups. The agent owns the Xfce desktop, DSH Standard profile and editable watchdogs
after one-time activation.

Start with [operations](docs/operations.md) and a private copy of
[deployment.example.yaml](deployment.example.yaml) named `deployment.local.yaml` in the repository root.
[Architecture](docs/architecture.md) covers the trust boundaries and delivery
limitations. [Suspend trials](docs/suspend-trials.md) must precede a temporary
stop helper. Use ordinary shutdown until then.

## Development

Use Python 3.12 and Node 24.22.3. The root Python project supplies Ansible and
tests. The guest receives only the committed `runtime/` tree and rendered
private configuration. Keep secrets, profiles, images and backups outside Git.

```sh
uv sync --locked --group test --python 3.12
npm --prefix runtime ci --ignore-scripts
npm --prefix runtime test
uv run pytest -q
DSH_INTEGRATION=1 uv run pytest -qs tests/test_dsh_integration.py
```

The DSH tests run unmodified upstream code against a local scripted Messages
endpoint. They use synthetic inputs and credentials. See
[dependency maintenance](docs/dependencies.md) for override rationale and
[operations](docs/operations.md) for physical acceptance and separate activation.
