# Releasing (maintainers)

## One-time setup

1. **PyPI trusted publishing.** On pypi.org, under the `datafitch-cli` project (or, before the
   first release, under *Your account > Publishing > Add a pending publisher*), add a GitHub
   publisher:
   - owner: `datafitchorg`, repository: `datafitch-cli`
   - workflow: `release.yml`
   - environment: `pypi`

   No API token is created or stored; PyPI trusts that workflow, in that environment, only.
2. **The `pypi` environment.** In the repository's *Settings > Environments*, create `pypi`, and
   add required reviewers so every release waits for a person to approve it.
3. **Branch protection** on `main`: require pull requests, and the CI checks to pass.
4. **Secret scanning and push protection** in *Settings > Code security*: turn both on. They are
   free for public repositories and stop known token formats at `git push`.
5. **Private vulnerability reporting** in *Settings > Code security*: turn it on (SECURITY.md
   points reporters to it).
6. **The private deny-list secret.** Add a repository secret `PUBLIC_DENYLIST` with the internal
   names CI must refuse, one regular expression per line (see CONTRIBUTING.md).

## Each release

1. If the platform's plugin rules changed, sync them first:

   ```console
   $ python scripts/sync_from_core.py <path to the platform checkout>
   ```

2. Set the version in both `pyproject.toml` and `src/datafitch_cli/__init__.py`, and add a section
   to `CHANGELOG.md`.
3. Open a pull request; merge it when CI passes.
4. Tag the merge commit and push the tag:

   ```console
   $ git tag v0.2.0
   $ git push origin v0.2.0
   ```

5. The release workflow checks the tag matches the version, runs the tests and the public checks,
   builds, waits for approval in the `pypi` environment, publishes to PyPI and creates a GitHub
   release with the files.

## Versioning

Semantic versioning. A new rule that makes the CLI refuse plugins it used to accept is a minor
version at least; a change to a command's options or output format that scripts may rely on (the
`--json` reports, exit codes) is a major version.

## Hardening the workflows further

The workflows pin actions by version tag, and Dependabot proposes updates weekly. For stricter
supply-chain control, pin each action to a full commit SHA (with the version in a comment);
Dependabot keeps SHA pins updated too.
