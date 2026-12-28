#!/usr/bin/env python3
"""run_all.py - synthrom test runner (house print format:
'<suite>: <n> pass, <n> fail'). Exits nonzero on any failure."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import test_assembler  # noqa: E402
import test_disasm  # noqa: E402
import test_boot_s1  # noqa: E402
import test_boot_s2  # noqa: E402
import test_boot_s3  # noqa: E402
import test_boot_s4  # noqa: E402
import test_boot_s5  # noqa: E402
import test_boot_s7  # noqa: E402
import test_boot_s8  # noqa: E402
import test_boot_s9  # noqa: E402
import test_boot_s10  # noqa: E402
import test_boot_s11  # noqa: E402
import test_boot_s12  # noqa: E402
import test_boot_s13  # noqa: E402
import test_boot_s14  # noqa: E402
import test_boot_s15  # noqa: E402
import test_petscii  # noqa: E402


# Run every suite, even after a failure. The return codes are joined with
# OR, so one failure is enough for a nonzero exit code. There is no suite
# s6.
def main():
    rc = test_assembler.run()
    rc |= test_disasm.run()
    rc |= test_boot_s1.run()
    rc |= test_boot_s2.run()
    rc |= test_boot_s3.run()
    rc |= test_boot_s4.run()
    rc |= test_boot_s5.run()
    rc |= test_boot_s7.run()
    rc |= test_boot_s8.run()
    rc |= test_boot_s9.run()
    rc |= test_boot_s10.run()
    rc |= test_boot_s11.run()
    rc |= test_boot_s12.run()
    rc |= test_boot_s13.run()
    rc |= test_boot_s14.run()
    rc |= test_boot_s15.run()
    rc |= test_petscii.run()
    return rc


if __name__ == '__main__':
    sys.exit(main())
