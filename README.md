# Agent VM

An independent source repository for a persistent DSH agent on Ubuntu 26.04,
with Ansible provisioning, an Xorg/SPICE desktop, dedicated Android phone,
two editable watchdogs, and three rotating full-disk backups.

Read [operations](docs/operations.md) to provision, access, stop, update or
recover it, and [architecture](docs/architecture.md) for boundaries and decisions.
Use [deployment.example.yaml](deployment.example.yaml) for a private deployment
outside this repository. All identity inputs are required. The supplied prompts
remain behaviorally unchanged; later prompt changes need explicit approval.

```sh
uv sync --locked --group test --python 3.12
uv run pytest -q
npm ci --ignore-scripts
npm test
DSH_INTEGRATION=1 uv run pytest -q tests/test_dsh_integration.py
```

Node 24.22.3 is required. The integration test starts real pinned DSH and local
scripted inference using synthetic credentials. Physical acceptance tests are
separately opt-in; a successful unit run does not certify the VM/phone boundary.
No runtime credential, personal deployment input, rendered prompt, VM image,
or backup belongs in this repository. `../.env` is parsed as data, never sourced.
