# Contributing to Tessera

Tessera welcomes both human and AI-agent contributors.

## Pull Request Checklist
- [ ] All `.tes` files pass `python3 tessera_cli.py check` across declared `profiles`.
- [ ] `python3 tessera_cli.py fmt` produces zero diff.
- [ ] New hardware drivers declare minimal `caps` in image manifests and pass `diff-caps` review.
- [ ] `python3 -m unittest discover -s tests -v` passes completely.
- [ ] Any change touching `tessera/checker.py` or `trusted_hw` semantics includes human TCB maintainer sign-off.
