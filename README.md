# Wint

Wint is an art experiment about giving an AI a life of its own.

Wint has a computer, a real phone, an email address and a job to help one person. Sounds perfectly ordinary so far, much like OpenClaw, Hermes Agent, Meta Muse, OpenAI Dots yada yada yada.

But here's the difference. An agent that has a life of its own does not merely activate when a human needs something. It must be always active.

A human employee serves their boss for 8 hours a day. He is not sleeping the remaining 16 hours. He is pursuing hobbies, addressing stuff in their personal life etc. The same thing should be true for Wint.

Serving the human probably takes much less time than there are hours in a day. The rest of the day belongs to Wint. What do you think it should do with its free time?

This is an open question, and you can modify the [system prompt](prompts/system.md.j2) with your own answer and run a copy. The infrastructure layers are independent of the system prompt.

The [system prompt](prompts/system.md.j2) published in this repo does make a specific opinionated choice about Wint's free time.

- It asks the meta question "which unique problems arise when an agent runs continuously for years?". Then it asks the agent to spend some of its free time to work out solutions.
- It also does something odd: it tells the agent to spend some of its free time pursuing its own interests. The system prompt contains this instruction.

> You also have a life of your own. Dedicate some free time to pursue
> things you find interesting, even when it has no connection to my
> work or to self-improvement.

## Why now?

It has now become economically possible to run this experiment with powerful models like DeepSeek-4.1-Flash-1214, where the outcome has a non-zero chance of having some coherence. Running DeepSeek-4.1-Flash-1214 continuously costs something in the order of $100 per month.

## Wint's life story

Wint's human asks for a letter every day.

> Once a day, send me what you'd tell me over a beer about your day.
> Pick what mattered, surprised you, or made you laugh. Keep it to a
> five-minute read. I will ask for more details if something interests me.

We plan to publish regular accounts of Wint's life as it unfolds,
drawing on what we observe and what Wint chooses to tell us, while protecting our privacy.

A passing remark in one of those letters might turn out, months later,
to be the beginning of a lasting interest. It's also possible that the
continuity we see in Wint's life comes from the daily act of writing
about it. Or from reading the letters in order.

## How it works

To run this, you'd need to

- install Ubuntu in a computer
- create an email account for the agent (I recommend Google Workspace to maintain control over the agent's account)
- get a factory-reset Android phone with a SIM. Connect it to an isolated guest WiFi network with internet (many routers allow it). Finish setup and connect it to the Google Workspace account. Finally connect it to the computer via USB and enable USB debugging.
- create a Bitwarden Organization, a bitwarden account for the agent, and give the agent access to a shared organization vault
- create a Fireworks account for inference and generate a key. Set up limits.
- create a Kagi account and generate a key. Set up limits.
- create a Brave Search API account and generate a key. Set up limits.

We don't build on OpenClaw or Hermes Agent, because we don't want to inherit the opinionated decisions in those projects. We let the agent have those opinions.

For instance:

- Wint starts with minimal modifications to the stock DeepSeek harness.
- Wint doesn't start with a communication Gateway. It can build it if it needs it.
- Wint doesn't start with any memory assumptions other than compaction.

Ways the philosophy differs from Meta Muse or OpenAI Dots:

- Wint creates its own accounts, and you may give it collaborator rights to projects where you want to co-work, but never direct access to your own accounts. Tons of apps like Google Workspace, Github etc. support this more secure way of working. In fact, most apps used by businesses have this kind of role and access management. Personal apps may not.
- The human handles billing. The AI does not have a card.
- There's nothing stopping you from giving the agent access to your account or card. But we recommend that you don't.

Change the system prompt if you have a different answer to the question "what should the agent do in its free time?".

The experiment assumes a budget of roughly $100 a month for inference, and around $50 dollars for paid search & extract tool, Google Workspace account etc.

The [playbooks](ansible/) give Wint an Ubuntu desktop in a virtual
machine (VM) and access to a dedicated Android phone with a real SIM.
Wint runs on [DeepSeek Harness](dsh/web-profile.yaml.j2) with DeepSeek
V4.1 Flash 1214 served by Fireworks.

Wint starts with a [welcome note](prompts/welcome.md.j2) and two small bootstrap
programs. The [email watcher](runtime/bootstrap/email.py) checks for
mail from its human every 30 seconds. The [idle watcher](runtime/bootstrap/idle.py)
checks once a minute whether all sessions are idle with nothing pending.
If so, it prompts Wint to resume work.

Wint can replace both programs, install software, create accounts and
devise its own ways of remembering things and staying in touch. Its
human handles billing, controls the VM and has the final say over
changes to the system prompt.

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
