# Agent VM

I'm giving an AI agent its own computer and a real phone. I want to see
what happens when it runs around the clock for months.

The idea is to work together much as I would with a remote colleague. I
email the agent a request, go about my day, and hear back when it has a
result or needs a decision. It can install software, write code, and create
its own accounts. If we decide to switch from email to a messaging app,
I'd like the agent to set that up on its phone.

## What does the agent do between requests?

My requests come first, but they might fill only a few hours of the day.
I'd like the agent to spend some of the remaining time figuring out how
to work well over the long term.

Suppose I teach it something in January. By June, the original conversation
may no longer be in the model's context. Will the agent remember the lesson
and recognize when to apply it? If it misses an opportunity, can it spot
that mistake by reviewing its own work?

The [system prompt](prompts/system.md.j2) asks the agent to design its own
ways to remember things and track commitments. It also asks the agent to
review its transcripts, audit its devices and accounts for privacy and
security problems, and periodically simplify what it has built.

I'm also curious about when more time buys a better result. If the agent
has a week to speed up a program and finds a good improvement in an hour,
what could it try next? How much faster could it make the program by Friday?

The agent can also pursue interests of its own. I've asked for a short
daily report about what mattered, surprised it, or made it laugh.

## What the repository sets up

The [Ansible playbooks](ansible/) automate the initial setup. They create
an Ubuntu 26.04 virtual machine (VM) on your computer, install an Xfce
desktop and Brave browser, and connect a dedicated Android phone over USB.
You can open the same desktop the agent sees or log in over SSH.

Inside the VM, DeepSeek Harness (DSH) manages conversations and gives the
model tools to run commands, browse the web, edit documents, and operate
the phone. The default model is DeepSeek V4.1 Flash 1214, served by Fireworks.

On activation, the agent receives a [welcome note](prompts/welcome.md.j2)
and two small programs start running in the VM.

- The [email watcher](runtime/bootstrap/email.py) checks the agent's Gmail
  inbox every 30 seconds and passes along messages from you, even while the
  agent is busy. The agent handles replies.
- The [idle watcher](runtime/bootstrap/idle.py) checks once a minute. If no
  session is working or has anything queued, it prompts the main session
  to resume work.

The agent can change or replace both programs. It can also modify the
harness and build new tools. The system prompt asks it to get your approval
before changing the prompt itself.

You control when the VM runs, how it connects to the network, and how its
disk is backed up. Stopping the VM stops the agent.

## Before you run it

**The agent has administrator access inside the VM.** It can read its
credentials, use real accounts, and spend money on model calls while
you're away. The model runs remotely, so prompts and screenshots can
leave the VM. Review the [trust boundaries](docs/architecture.md) before
giving it access.

The current setup uses an Ubuntu host with KVM hardware virtualization,
a dedicated Android phone with a SIM and isolated Wi-Fi, and separate
accounts for the agent. Start with the [operations guide](docs/operations.md)
and [example configuration](deployment.example.yaml). Provisioning and
activation are separate steps. In between, you can
[check isolation and test the tools](docs/operations.md#access-and-acceptance).

For a [temporary stop](docs/operations.md#suspend-and-resume), use
`sudo agent-vm-power suspend` and later `sudo agent-vm-power resume`
on the host. The resume command reminds you to message the agent manually.
Use ordinary shutdown for maintenance.

## Development

Use Python 3.12 with uv and Node.js 24.22.3 with npm. The root Python
project supplies Ansible and tests. The guest receives the committed
[`runtime/`](runtime/) tree and rendered private configuration. Keep
secrets, profiles, images and backups outside Git.

```sh
uv sync --locked --group test --python 3.12
npm --prefix runtime ci --ignore-scripts
npm --prefix runtime test
uv run pytest -q
DSH_INTEGRATION=1 uv run pytest -qs tests/test_dsh_integration.py
```

The DSH tests run unmodified upstream code against a local scripted Messages
endpoint. They use synthetic inputs and credentials. See
[runtime dependencies](docs/architecture.md#runtime-dependencies) for override rationale and
[operations](docs/operations.md) for physical acceptance and separate activation.
