# Security policy

## Supported versions

Mampio is a hosted service, not a released package. Security fixes go into the `main` branch of this repository
and are deployed to the running service at [app.mampio.com](https://app.mampio.com/). There are no older versions
that receive fixes.

## Reporting a vulnerability

Please report vulnerabilities privately through GitHub's
[Report a vulnerability](https://github.com/diefenbach/mampio/security/advisories/new) button on the
Security tab. Do not open a public issue or pull request for a vulnerability.

Please include:

- the affected part (web app, API or MCP server) and URL,
- the steps to reproduce the problem,
- the impact: what an attacker can do and which permissions they need.

Please test only with your own account and data, and do not access, change or delete data of other users.

## What happens next

- You get an acknowledgement and a first assessment within a few working days.
- If the report is confirmed, we fix it on `main`, deploy the fix to app.mampio.com, and publish a
  [GitHub security advisory](https://github.com/diefenbach/mampio/security/advisories) when that helps users. The
  advisory credits you if you want to be named.

## Scope

This policy covers the code in this repository: the Mampio web app, its API and its MCP server.

- The website [mampio.com](https://mampio.com/) is maintained elsewhere and is not covered here.
- Vulnerabilities in Django or other dependencies are reported to the project concerned.
