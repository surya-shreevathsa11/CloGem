# Releasing Clogem

A release is a tag. Pushing `vX.Y.Z` makes GitHub Actions test the code, build the tarball, publish it to npm **with provenance**, and create the GitHub release. Nothing is published from a laptop.

The npm package, the Python package and the docs all live in `npm-cli/`. Every command below is run from that folder.

## One-time setup (the owner does this once)

1. **Pick how the workflow signs in to npm.** Either:
   - *Trusted publishing (recommended, no token).* On npmjs.com open the package, then Settings, Trusted publisher, and add GitHub Actions with repository `surya-shreevathsa11/CloGem`, workflow `release.yml` and environment `npm-release`. Leave the `NPM_TOKEN` secret unset.
   - *A token.* Create an automation token with publish rights and save it as the repository secret `NPM_TOKEN`.
2. **Create the `npm-release` environment** (repository Settings, Environments) and add yourself as a required reviewer. Every publish then waits for your approval, which keeps a second check between a pushed tag and the registry.
3. Keep two-factor authentication (a security key) on the npm account.

## Before a release

- [ ] Every issue in the release is closed and `prod` is green on the **CI** workflow.
- [ ] Choose the version (`x.y.z`, for example `0.2.0`) and set it in both files:

  ```bash
  python scripts/set-version.py 0.2.0
  ```

  A test fails when `package.json` and `pyproject.toml` disagree.
- [ ] Move the `Unreleased` notes in `CHANGELOG.md` under a `## 0.2.0 (YYYY-MM-DD)` heading.
- [ ] If the Python dependencies changed, regenerate the pinned versions on the oldest supported Python and re-run the tests:

  ```bash
  PYTHON=python3.10 scripts/update-constraints.sh
  ```

- [ ] Look at exactly what will be published:

  ```bash
  npm pack --dry-run
  ```

  It must list `npm/bin`, `npm/lib`, `npm/scripts/postinstall.js`, `clogem/` (including `clogem/ai` and `clogem/data`), `constraints.txt`, `LICENSE`, `CHANGELOG.md`, `README.md`, `pyproject.toml` and the two shipped docs, and nothing from `tests/`, `.github/` or `scripts/`. `scripts/smoke_install.py` checks the same list.
- [ ] Run the real thing locally once (about a minute):

  ```bash
  python scripts/smoke_install.py
  ```

  It packs the tarball, installs it into a throwaway home, and runs `--version`, `setup --yes`, `doctor`, `update --check` and `uninstall`.
- [ ] Commit the version bump on a branch, open a pull request into `prod`, and merge it when CI is green.

## Release

```bash
git checkout prod && git pull
git tag v0.2.0
git push origin v0.2.0
```

The **Release** workflow then:

1. checks that the tag matches `package.json`;
2. runs the Python tests and the launcher tests;
3. runs the smoke install on the tarball that will be published;
4. waits for your approval (the `npm-release` environment);
5. runs `npm publish --provenance --access public`;
6. creates the GitHub release for the tag with generated notes (paste the matching `CHANGELOG.md` section into it).

`publishConfig` in `package.json` turns provenance on, so a hand-run `npm publish` from a laptop fails on purpose: provenance needs the GitHub Actions identity.

## Publishing from your own machine (no provenance)

If you publish by hand instead of from CI, sign in with the browser and override the provenance default (the badge needs CI):

```bash
npm login --auth-type=web          # opens a browser; approve the sign-in
npm publish --provenance=false --access public
```

Then still push the `vX.Y.Z` tag. The workflow notices the version is already on npm, skips the publish step, and creates the GitHub release. A version published this way has no provenance badge; use the CI path above when you want one.

## After a release

- [ ] The package page on npmjs.com shows the **Provenance** badge, linking to the commit and workflow run.
- [ ] Verify it from a clean machine (no Clogem installed):

  ```bash
  npm install -g @shywolf/clogem
  npm audit signatures      # registry signatures and provenance attestations
  clogem --version
  clogem doctor
  ```

- [ ] On a machine with the previous version installed, `clogem update` works (and, for the first release after 0.1.9, check the memory file survived: the copy-only install script saves it).
- [ ] Announce it and close the milestone.

## If something is wrong

- npm only allows unpublishing within 72 hours, and a published version should not be removed anyway. Mark it with `npm deprecate @shywolf/clogem@0.2.0 "reason; use 0.2.1"` and publish a fixed version.
- Never reuse a version number or move a tag. Fix forward with the next patch version.
- If the workflow failed before the publish step, nothing reached npm: fix the cause, delete the tag locally and on GitHub (`git tag -d v0.2.0 && git push origin :refs/tags/v0.2.0`), and tag again.

## Branch and tag names

The default branch is `prod`. Release tags are `vX.Y.Z`. Work happens on `feat/`, `fix/` and `chore/` branches that are merged into `prod` by pull request.
