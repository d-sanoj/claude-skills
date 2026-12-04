# Before / after: the skills repo's own README

The checker ran on this repo on December 4, 2026, before the fix. The list
ended like this — ten entries, then a jump:

```markdown
- **Flake hunter** — [flake-hunt](flake-hunt): find the flaky test before it
  eats your morning — run the suite N times, name every test that changed its
  answer, isolate each suspect alone, and quarantine what it finds. Tenth skill
  in this repo.
- **Readme runner** — [readme-run](readme-run): run every runnable example in
  a README, in order and standalone, and name the ones that fail for a reader
  who copies them. Thirteenth skill in this repo.
```

```text
$ python3 scripts/sync-readme.py --check
README list: 11 entries; folders on disk: 13
missing from the list: link-guard, dead-code-hunt
wrong ordinal: readme-run
```

"Wrong ordinal" is the tell: readme-run is the 11th entry in the list as
written, so "Thirteenth" is wrong for the list — right for the repo, wrong
for the list. That contradiction is what a missing entry looks like from the
inside.

```text
$ python3 scripts/sync-readme.py
README list: 11 entries; folders on disk: 13
missing from the list: link-guard, dead-code-hunt
wrong ordinal: readme-run
fixed: added link-guard as Eleventh
fixed: added dead-code-hunt as Twelfth
```

After the fix, the same two lines sit between Tenth and Thirteenth, and the
diff is two added lines and nothing else:

```markdown
- **Flake hunter** — [flake-hunt](flake-hunt): find the flaky test before it
  eats your morning — run the suite N times, name every test that changed its
  answer, isolate each suspect alone, and quarantine what it finds. Tenth skill
  in this repo.
- **Link-guard** — [link-guard](link-guard): audit the links in a repo's
  Markdown files before a reader finds the dead ones. Eleventh skill in this
  repo.
- **Dead-code-hunt** — [dead-code-hunt](dead-code-hunt): triage dead-code
  detector output instead of trusting it. Twelfth skill in this repo.
- **Readme runner** — [readme-run](readme-run): run every runnable example in
  a README, in order and standalone, and name the ones that fail for a reader
  who copies them. Thirteenth skill in this repo.
```

Readme-run's "Thirteenth" needed no change — once the two missing entries
are in, it is thirteenth again.

```text
$ python3 scripts/sync-readme.py --check
README list: 13 entries; folders on disk: 13
in sync
```

The generated entries are deliberately plain: each is the first sentence of
the skill's own SKILL.md frontmatter description, with its first letter
lowercased to match the list style. The author can polish the wording
afterwards — the checker will not touch it again.

The test suite (`tests/run_skill_tests.py`) covers the other shapes of drift
on small fake repos: an orphan entry with no folder, a duplicated entry, a
wrong ordinal with the wording left alone, entries in the wrong order, and an
empty list. All 10 tests pass.
