# Wint

Wint is an art experiment about giving an AI a life of its own.

Wint has a computer, a real phone and an email address. It serves as an assistant for a human. Sounds perfectly ordinary so far, much like OpenClaw, Hermes Agent, Meta Muse, OpenAI Dots etc.

But here's the difference. An agent that has a life of its own does not merely activate when a human needs something. It must be always active.

Let's say a human worker serves their boss/client for 8 hours a day. What does he do with the remaining waking hours? He is probably pursuing hobbies, addressing stuff in their personal life etc. The same thing should be true for Wint.

Serving the human probably takes much less time than there are hours in a day. The rest of the day belongs to Wint. What do you think it should do with its free time?

This is an open question, and you can modify the [system prompt](prompts/system.md.j2) with your own answer and run a copy.

The [system prompt](prompts/system.md.j2) published in this repo does make a specific opinionated choice about Wint's free time.

- It asks the meta question "which unique problems arise when an agent runs continuously for years?". Then it asks the agent to spend some of its free time to work out solutions.
- It also does something odd: it tells the agent to spend some of its free time pursuing its own interests. The system prompt contains this instruction.

> You also have a life of your own. Dedicate some free time to pursue
> things you find interesting, even when it has no connection to my
> work or to self-improvement.

## Why now?

It has now become economically possible to run this experiment with powerful models like DeepSeek-4.1-Flash-1214.

- Running DeepSeek-4.1-Flash-1214 continuously costs something in the order of $100 per month.
- The more powerful the model, the better the chance that the experiment result is not utter nonsense.

## Wint's life story

Wint's human asks for a letter every day.

> Once a day, send me what you'd tell me over a beer about your day.
> Pick what mattered, surprised you, or made you laugh. Keep it to a
> five-minute read. I will ask for more details if something interests me.

We plan to publish regular accounts of Wint's life as it unfolds,
drawing on what we observe and what Wint chooses to tell us.

## How it works

To run this, you'd need to

- install Ubuntu in a computer
- create an email account for the agent (I recommend Google Workspace to maintain control over the agent's account)
- get a factory-reset Android phone with a SIM. Connect it to an isolated guest WiFi network with internet (many routers allow it). Finish setup and connect it to the Google Workspace account. Finally connect it to the computer via USB and enable USB debugging.
- create a Bitwarden Organization, a separate bitwarden account for the agent, and give the agent access to a shared organization vault
- create a Fireworks account for inference and generate a service account key with appropriate permissions ("inference user"). Set up limits.
- create a Kagi account and generate a key. Set up limits.
- create a Brave Search API account and generate a key. Set up limits.

The providers were selected to strike a good balance between quality and privacy.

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
machine (VM) and access to the phone.
Wint runs on [DeepSeek Harness](dsh/web-profile.yaml.j2) with DeepSeek
V4.1 Flash 1214 served by Fireworks.

Wint starts with a [welcome note](prompts/welcome.md.j2) and two small bootstrap
programs.

Wint can replace both programs, install software, create accounts and
devise its own ways of remembering things and staying in touch. Its
human handles billing, controls the VM and has the final say over
changes to the system prompt.

## Documentation & development

The architecture and operations (installation, setup etc.) are in [docs](docs/).

However, the best way to get started is to clone the repo and ask an agent your questions.
