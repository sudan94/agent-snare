# Security policy

## Reporting a vulnerability

Please **do not open a public issue**. Report it privately through GitHub:
[Report a vulnerability](https://github.com/sudan94/agent-snare/security/advisories/new)
(Security tab → "Report a vulnerability").

Include what you found, how to reproduce it and which version you used. You will get an answer in
the advisory; once a fix is released, the advisory is published with credit to you unless you
prefer otherwise. agent-snare is maintained by one person, so replies are best effort.

## Supported versions

| Component | Supported |
|---|---|
| `sudan94/laravel-snare` 1.x | yes, latest minor release |
| `ghcr.io/sudan94/snare-collector` 1.x | yes, latest minor release |
| anything before 1.0 | no |

## What counts as a vulnerability

agent-snare puts bait on purpose: fake `.env` files, fake keys and a fake admin login are meant to
be found. These are vulnerabilities:

- A decoy that exposes **real** data or reaches the real database, files or shell.
- A way to make the package slow down or break the real app (for example, through the detection
  middleware or event writing).
- Forging or replaying events that the collector accepts (signature or timestamp bypass).
- The collector or tarpit used to make requests to other systems, or to send content that tells a
  visitor's software to run commands or contact anything.
- Personal data (IP addresses, user agents, typed logins) kept longer than the retention period or
  exposed through the dashboard views.

Not vulnerabilities (they are known and documented in the README's Limitations):

- That a careful attacker can recognise the decoys as decoys, or avoid them.
- That the score can be lowered by changing IP or user agent.
- Anything in `lab/`: the attacker agent and demo app are research tools, not for production.
