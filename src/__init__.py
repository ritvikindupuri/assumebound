"""AssumeBound broker package.

The Lambda handlers are loaded as ``api.handler`` and ``audit_checkpoint.handler``
from ``CodeUri: src/``. Tests and the integration suite import this tree as
``src.*``. This file makes ``src`` a regular package so ``src.api`` is an
attribute of ``src`` after import.
"""
