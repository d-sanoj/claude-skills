# expected exception

The example raises exactly the exception the README shows, with
the stack abbreviated as `<...>`.

```python
>>> open("path/to/my/own/translation/catalog.mo", "rb").read()
<...>
FileNotFoundError: [Errno 2] No such file or directory: 'path/to/my/own/translation/catalog.mo'
```
