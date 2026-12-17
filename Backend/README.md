# Local backend

The Mac app launches this backend on a loopback port and authenticates its requests with an in-memory token. Release bundles include a local helper for Apple device authentication, built from `native/apple_device.m`. A source build is described in the [project README](../README.md).

Run the backend tests from the repository root with:

```sh
uv venv .backend-venv --python 3.12
uv pip install --python .backend-venv/bin/python -r Backend/requirements.txt
PYTHONPATH=Backend .backend-venv/bin/python -m pytest Backend/tests
```

Keep Apple sessions, key files, and report caches out of the repository.
