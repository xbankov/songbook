# Security policy

## Supported versions

Songbook has no numbered releases yet. Security fixes go to the `main`
branch and the `latest` Docker image. Update to the current `main` before
you report a problem.

## Reporting a vulnerability

Do not open a public issue, discussion or pull request for a security
problem.

- Report it privately through GitHub: the repository's **Security** tab,
  then **Report a vulnerability**
  ([direct link](https://github.com/xbankov/songbook/security/advisories/new)).
- Include the affected version or commit, the steps to reproduce, and the
  impact you expect.
- Do not include real passwords, secret keys or song data from a live
  instance.

You should get a first answer within 7 days. Songbook is maintained by one
person in their spare time, so a fix can take longer; you will hear how it
is going. Once a fix is released, the advisory is published, with credit to
you if you want it.

## Scope

- In scope: the code in this repository and the Docker images built from it.
- Out of scope: a misconfigured self-hosted instance (for example, the
  default `SECRET_KEY` or a public database port), and problems in
  third-party sites that Songbook imports from.
