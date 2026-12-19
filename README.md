# Wint

Wint is an art experiment about giving an AI a life of its own.

- Wint has a computer, a real phone and an email address. 
- It serves as an assistant for a human. 

Sounds perfectly ordinary so far. OpenClaw, Hermes Agent, Meta Muse, OpenAI Dots and plenty of other products do just that.

So what's the difference? 

An agent that has a life of its own does not merely activate when a human needs something. **It must be always active.**

Think of a human worker, who serves their boss/client for 8 hours a day. What does he do with the remaining waking hours? He is probably pursuing hobbies, socializing, addressing stuff in their personal life etc. The same thing should be true for Wint.

Assuming Wint's boss has an usual workload, serving the human probably takes much less time than there are hours in a day. **The rest of the day belongs to Wint.** 

What do you think it should do with its free time?

The [system prompt](prompts/system.md.j2) published in this repo makes an opinionated choice about Wint's free time.

- It asks the meta question "which unique problems arise when an agent runs continuously for years?". Then it asks the agent to spend some of its free time to work out solutions.
- It also does something odd: it tells the agent to spend some of its free time pursuing its own interests. The system prompt contains this instruction.

  > You also have a life of your own. Dedicate some free time to pursue
  > things you find interesting, even when it has no connection to my
  > work or to self-improvement.

If you think an agent should do something else in its free time, you can modify the [system prompt](prompts/system.md.j2) with your own ideas and run a copy.

## Why now?

It has now become economically possible to run this experiment with powerful models like DeepSeek-4.1-Flash-1214.

- Running DeepSeek continuously costs about $100 per month.
- DeepSeek is powerful, which means that there's a chance that the experiment result is not utter nonsense.

## Wint's life story

We plan to publish regular accounts of Wint's life as it unfolds,
drawing on what we observe and what Wint chooses to tell us.

## Documentation & development

The [design principles](docs/design.md) explain which decisions
we leave to Wint and which ones we keep under human control.
See the [operations manual](docs/operations.md) to run your own copy.

However, the best way to get started is to clone the repo and ask an agent for step-by-step explanations and help.
