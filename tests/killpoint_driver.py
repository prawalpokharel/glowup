"""Run one glowup command and stop it at a chosen write point.

    python killpoint_driver.py <N> <SIGNAL> <glowup arguments...>

glowup calls ``fsutil._tick`` just before every change to the disk, and in
the middle of every file write. This driver replaces that hook with a
counter and sends SIGNAL to its own process at the Nth point. With N = 0 it
only counts and prints ``TICKS=<count>``.
"""
import os
import signal
import sys

from glowup import cli, fsutil

target = int(sys.argv[1])
signum = getattr(signal, "SIG" + sys.argv[2])
count = 0


def tick(label):
    global count
    count += 1
    if count == target:
        os.kill(os.getpid(), signum)


fsutil._tick = tick
# A test run started in the background (`pytest &`) inherits an ignored SIGINT,
# and Python then leaves it ignored. Put Ctrl-C back so the test means something.
if signal.getsignal(signal.SIGINT) is signal.SIG_IGN:
    signal.signal(signal.SIGINT, signal.default_int_handler)
code = cli.main(sys.argv[3:])
if target == 0:
    print(f"TICKS={count}")
sys.exit(code)
