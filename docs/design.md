# Wint's design principles

We give Wint root access to its own Ubuntu VM so it can redesign the
software that runs it. We're interested in what kind of agent harness
Wint would build after living with its own design decisions for a year.

DeepSeek harness is a good fit because it's "everything is a plugin" idea makes it easy for the agent to change the harness.

## Leave the design of the agent open

We don't build on OpenClaw or Hermes Agent, because we don't want to inherit the opinionated decisions in those projects. We let the agent have those opinions.

Take memory. Wint starts with stock DeepSeek Harness and context
compaction. Suppose it forgets a commitment. Was the commitment lost
during compaction? Did Wint keep a perfectly good record and never
consult it? Those failures call for different remedies. The
[system prompt](../prompts/system.md.j2) asks Wint to review its own
transcripts so it can spot failures its human might miss and decide
what to change.

The same applies to communication. Wint starts with email and a
dedicated Android phone with a SIM. If we want to talk over a
different channel, Wint can install the app, register an account and
work out how to stay reachable.

Thus, Wint's harness is as minimal as possible. It's basically stock DeepSeek harness, with a few exceptions.

For example, to ensure Wint can fulfill its two main responsibilities, which are to stay non-idle and to respond immediately to its primary human, we help it a bit by providing two bootstrap programs that wake Wint when it is idle and forwards the primary user's emails to Wint. This is to ensure Wint doesn't struggle to fulfill its responsibilities immediately after being born. However, the intention is that these bootstrap programs are temporary and Wint would change them when it deems appropriate.

To make the DeepSeek harness a bit more powerful than it already is, we give sessions access to the harness' web API, which gives it full power to influence its own session and other sessions.

## Share one computer

Wint can share a computer with its human. When the human needs all
the CPU and RAM, they can
[suspend the VM](operations.md#suspend-and-resume) and later resume it
with all its running processes intact.

Whenever the VM boots, Wint starts automatically and the harness attempts to
resume interrupted sessions.

## Keep accounts separate

No account sharing; Wint creates its own accounts. You may invite its
account as a collaborator to your projects, but it never impersonates
you by using your accounts. Most apps used by businesses, such as
Google Workspace, Github etc. allow this way of working along with
proper role and access management. Personal apps may not.

You can revoke Wint's access to a project without changing your own
credentials.

## Enforce hard limits outside the VM

Wint can disable the guest firewall, even by accident. The host
therefore filters the VM's traffic to isolate it from local devices.
The phone needs separate network isolation.

The human handles billing and limits.
A spending cap only works if the provider enforces it and Wint lacks
permission to raise it.

## Choosing providers

The supplied integrations illustrate how cost, privacy and account
control affect provider choice.

- **Inference.** Requests can contain private conversations and screenshots.
  For a Fireworks deployment, check whether zero data retention covers the
  model and API features you plan to use.
- **Search and extraction.** Frequent searches make cost per query and
  query privacy important when evaluating a service like Brave Search.
  Reading pages locally with Crawl4AI avoids sending each URL to another
  provider. If local extraction misses important content, Wint can
  decide whether to share the URL with Kagi Extract for a second attempt.
- **Email.** A managed mailbox gives the human a way to recover the
  account. For example, a Google Workspace account can also serve as
  Wint's Google account on Android.

## Preserve what Wint builds

In this experiment, configuration drift may be the result we're looking
for. We provision the VM once and maintain the host separately.
The repository describes Wint's initial environment. Backups of the
guest disk preserve what Wint has made of it.
