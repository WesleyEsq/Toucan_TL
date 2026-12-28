# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Allow launching the engine via `python -m toucantl_engine`."""

from toucantl_engine.cli.main import main

if __name__ == "__main__":
    raise SystemExit(main())
