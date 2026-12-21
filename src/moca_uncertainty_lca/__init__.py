# SPDX-FileCopyrightText: 2026 Maria Höller, German Aerospace Center (DLR)
#
# SPDX-License-Identifier: GPL-3.0-or-later

# if the user has changed the environment variable BRIGHTWAY2_DIR, bw2data prints 
# a message on import; silence it in worker processes to avoid multiple reprints
# (this must stay above all other imports)
import contextlib
import io
import multiprocessing as mp

if mp.current_process().name == "MainProcess":
    import bw2data
else:
    with contextlib.redirect_stdout(io.StringIO()):
        import bw2data
        
from .monte_carlo import *

__version__ = "1.1.0"
