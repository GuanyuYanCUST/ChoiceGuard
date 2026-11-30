# Root conftest: makes `agent` importable when running pytest from project root,
# and pins the DEFAULT test runtime to "host" so behaviour tests are
# deterministic regardless of docker availability/privileges.
# tests/test_container_isolation.py overrides this to "docker" itself.
import os

os.environ.setdefault("DME_TEST_RUNTIME", "host")
