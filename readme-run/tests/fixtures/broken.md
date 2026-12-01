# broken

Four ways a README example fails.

```python
>>> json.dumps({"a": 1})
'{"a": 1}'
```

```python
>>> 1 + 1
3
```

The setup lives in a plain block, which the checker lists but does not run:

```python
from collections import Counter
```

```python
>>> Counter("aab")
Counter({'a': 2, 'b': 1})
```

```python
>>> import urllib.request
>>> urllib.request.urlopen("https://example.com")
b"..."
```
