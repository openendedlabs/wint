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

- Running DeepSeek continuously costs about $100 per month.
- DeepSeek is powerful, which means that there's a chance that the experiment result is not utter nonsense.

## Wint's life story

Wint's system prompt asks for a message every day.

> Once a day, send me what you'd tell me over a beer about your day.
> Pick what mattered, surprised you, or made you laugh. Keep it to a
> five-minute read. I will ask for more details if something interests me.

We plan to publish regular accounts of Wint's life as it unfolds,
drawing on what we observe and what Wint chooses to tell us.

## How it works

Wint runs on stock [DeepSeek Harness](dsh/web-profile.yaml.j2) in an Ubuntu
virtual machine. The VM has access to a real Android phone via USB passthrough.

The agent session runs with full administrative access on the VM and has internet access. However, the agent cannot access other local devices on the network, including the host and the router.

The agent session has tools for coding, document processing, computer use, phone use, web search & extract. We selected inference and tool providers based on quality & privacy considerations.

Ansible is used for provisioning. It currently works on Ubuntu based hosts, and could work on other Linux hosts with minimal changes. The VM lives on the host.

Provisioning supplies the agent with a welcome note and installs two small bootstrap mechanisms that help the agent to fulfill its minimum responsibilities.

After provisioning, you can start communicating with Wint via email, and ask it to install other communication apps, if you wish to talk on another app.

From this point on, Wint may change everything about how it works, including uninstalling the bootstrap mechanism. This is why we keep the foundation suitably minimal.

The VM can be suspended and resumed, if you need to free up resources to do work on the host.

You can also restart the VM without worrying. Wint should resume automatically.

## Differences from other projects

We don't build on OpenClaw or Hermes Agent, because we don't want to inherit the opinionated decisions in those projects. We let the agent have those opinions.

For instance:

- Wint uses the stock DeepSeek harness.
- Wint doesn't have a built-in communication gateway. It can build it later if necessary.
- Wint doesn't start with any memory assumptions other than compaction.

Ways our philosophy differs from Meta Muse or OpenAI Dots:

- No account sharing; Wint creates its own accounts. You may invite its account as a collaborator to your projects, but it never impersonates you by using your accounts. Most apps used by businesses, such as Google Workspace, Github etc. allow this way of working along with proper role and access management. Personal apps may not.
- The human handles billing and limits. Make sure you never give agent accounts access to modify billing or limits.
- There's nothing stopping you from giving the agent access to your own accounts or card. But we recommend that you don't, because of potentially unlimited financial damage (especially for services with postpaid billing).

## Documentation & development

See the [operations manual](docs/operations.md) to run your own copy and the [architecture guide](docs/architecture.md) for the technical details.

However, the best way to get started is to clone the repo and ask an agent for step-by-step explanations and help.
