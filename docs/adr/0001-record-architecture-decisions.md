# 0001. Record architecture decisions

**Status:** Accepted, 2026-12-16

## Context

Mampio's conventions live in [`AGENTS.md`](https://github.com/diefenbach/mampio/blob/main/AGENTS.md), and the reasons behind larger choices are scattered over
pull request descriptions. Someone who changes the app later, a person or an agent, needs to see why a choice was
made and what it costs before reversing it.

## Decision

We record each architecturally significant decision as a Markdown file in `docs/adr/`, numbered `NNNN-<slug>.md`,
in the short Nygard format: Status, Context, Decision, Alternatives considered, Consequences. A record fits on one
screen and links to the code, settings or pull request that implements it.

Accepted records are not rewritten. To change a decision, write a new record and mark the old one
"Superseded by NNNN". Fixing typos and broken links is fine.

## Alternatives considered

- **Pull request descriptions only:** they hold the detail, but are hard to find and say nothing once code moves on.
- **AGENTS.md only:** it states the rules, but not the reasons or the trade-offs.

## Consequences

- Good: the reasons and known limits of a decision are in the docs, next to the code, and built with them.
- Bad: records must be written when a decision is made; a forgotten record leaves a gap.
