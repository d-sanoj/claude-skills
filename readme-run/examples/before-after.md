# Before / after: the import that sits too low

The xmltodict shape, shrunk to the standard library so you can run
it without installing anything. xmltodict's README has exactly one
`import xmltodict`, and it sits in block 6 of 9 — everything above
it fails for a reader who starts at the top (19/25 in order, 11/25
standalone). This six-example README has the same shape with `json`
standing in for `xmltodict`.

## Before: 3/6 in order, 2/6 standalone

~~~markdown
# tinyxml — README (before)

A tiny XML helper, in the shape of xmltodict's README: the only
`import json` sits in block 4 of 5, so everything above it fails
for a reader who starts at the top.

```python
>>> json.dumps({"a": 1})
'{"a": 1}'
```

```python
>>> json.loads('{"a": 1}')
{'a': 1}
```

```python
>>> 1 + 1
3
```

The configuration is a plain block, listed not run:

```python
settings = {"indent": 2}
```

```python
>>> import json
>>> json.dumps({"b": 2})
'{"b": 2}'
```

```python
>>> json.dumps({"c": 3})
'{"c": 3}'
```
~~~

```bash
python3 scripts/readme-run.py check README.md
```

```text
README.md: 3/6 examples pass in order (2/6 standalone) in 1/5 blocks (1 plain python blocks listed, not run)
  block 1 (line 7): FAIL [in order 0/1, standalone 0/1] -- missing import/setup: 'json' is not imported yet at this point -- the README first imports it in a later section
  block 2 (line 12): FAIL [in order 0/1, standalone 0/1] -- missing import/setup: 'json' is not imported yet at this point -- the README first imports it in a later section
  block 3 (line 17): FAIL [in order 0/1, standalone 0/1] -- stale output: the code ran but the shown output no longer matches
  block 4 (line 28): PASS [in order 2/2, standalone 2/2]
  block 5 (line 34): FAIL [in order 1/1, standalone 0/1] -- needs earlier context: 'json' is defined in an earlier block (passes in order, fails standalone)
```

Three different failures in one file: blocks 1–2 use an import that
only appears later, block 3 shows output the code no longer produces
(`1 + 1` is 2, not 3), and block 5 passes only because block 4
imported `json` first — a reader who jumps straight to that section
fails. The plain `settings` block is listed, not run.

## The half fix: move the import to the top

The obvious fix is to move `import json` into block 1 and correct
`1 + 1` to 2. It fixes the in-order run — and the check still fails:

~~~markdown
# tinyxml — README (after)

The import moved to the top, and the stale output fixed.

```python
>>> import json
>>> json.dumps({"a": 1})
'{"a": 1}'
```

```python
>>> json.loads('{"a": 1}')
{'a': 1}
```

```python
>>> 1 + 1
2
```

The configuration is a plain block, listed not run:

```python
settings = {"indent": 2}
```

```python
>>> json.dumps({"b": 2})
'{"b": 2}'
```

```python
>>> json.dumps({"c": 3})
'{"c": 3}'
```
~~~

```bash
python3 scripts/readme-run.py check README.md
```

```text
README.md: 6/6 examples pass in order (3/6 standalone) in 2/5 blocks (1 plain python blocks listed, not run)
  block 1 (line 5): PASS [in order 2/2, standalone 2/2]
  block 2 (line 11): FAIL [in order 1/1, standalone 0/1] -- needs earlier context: 'json' is defined in an earlier block (passes in order, fails standalone)
  block 3 (line 16): PASS [in order 1/1, standalone 1/1]
  block 4 (line 27): FAIL [in order 1/1, standalone 0/1] -- needs earlier context: 'json' is defined in an earlier block (passes in order, fails standalone)
  block 5 (line 32): FAIL [in order 1/1, standalone 0/1] -- needs earlier context: 'json' is defined in an earlier block (passes in order, fails standalone)
```

6/6 in order, 3/6 standalone, exit code 1. Moving the import to
the top only moved the dependency: blocks 2, 4 and 5 still ride on
block 1's import. A reader who types from the top succeeds; a
reader who lands mid-page fails. That is the whole point of running
both modes — the in-order run alone would have called this fixed.

## After: every block imports what it uses

~~~markdown
# tinyxml — README (after)

Every block imports what it uses, so each section stands alone.

```python
>>> import json
>>> json.dumps({"a": 1})
'{"a": 1}'
```

```python
>>> import json
>>> json.loads('{"a": 1}')
{'a': 1}
```

```python
>>> 1 + 1
2
```

The configuration is a plain block, listed not run:

```python
settings = {"indent": 2}
```

```python
>>> import json
>>> json.dumps({"b": 2})
'{"b": 2}'
```

```python
>>> import json
>>> json.dumps({"c": 3})
'{"c": 3}'
```
~~~

```bash
python3 scripts/readme-run.py check README.md
```

```text
README.md: 9/9 examples pass in order (9/9 standalone) in 5/5 blocks (1 plain python blocks listed, not run)
  block 1 (line 5): PASS [in order 2/2, standalone 2/2]
  block 2 (line 11): PASS [in order 2/2, standalone 2/2]
  block 3 (line 17): PASS [in order 1/1, standalone 1/1]
  block 4 (line 28): PASS [in order 2/2, standalone 2/2]
  block 5 (line 34): PASS [in order 2/2, standalone 2/2]
```

## The result

| | Before | Half fix | After |
| --- | --- | --- | --- |
| Examples pass in order | 3/6 | 6/6 | 9/9 |
| Examples pass standalone | 2/6 | 3/6 | 9/9 |
| Blocks passing | 1/5 | 2/5 | 5/5 |
| Exit code | 1 | 1 | 0 |

Repeating one import line per block looks redundant. It is the fix:
each section is now a contract a reader can copy on its own, which
is the only contract a README can keep — readers land mid-page.
The same change in the real xmltodict README is `--setup`, not an
edit: `python3 scripts/readme-run.py check README.md --setup
"import json, xmltodict; from xmltodict import parse, unparse"`
takes it to 21/25 in both modes, which is the most a reader gets
without the README itself changing.
