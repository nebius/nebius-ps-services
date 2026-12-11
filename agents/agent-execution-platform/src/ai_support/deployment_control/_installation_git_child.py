"""Fixed POSIX resource-limited exec bridge, never a caller-selected script."""

import os
import resource
import sys

if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (256 * 1024 * 1024, 256 * 1024 * 1024))
    os.execve(sys.argv[1], sys.argv[1:], os.environ)
