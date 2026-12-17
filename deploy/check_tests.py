"""Run the full ERP test suite with bounded stalls and progress in the deployment log."""

import faulthandler
import sys
import time
import unittest
from pathlib import Path


STALL_SECONDS = 300


class ProgressResult(unittest.TextTestResult):
    def startTest(self, test):
        faulthandler.dump_traceback_later(STALL_SECONDS, exit=True)
        self.started = time.monotonic()
        self.stream.writeln(f'[{self.testsRun + 1}/{self.total}] {test.id()}')
        self.stream.flush()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        self.stream.writeln(f' · {time.monotonic() - self.started:.1f}s')
        self.stream.flush()
        # Include class fixtures and teardown in the stall guard.
        faulthandler.dump_traceback_later(STALL_SECONDS, exit=True)


def main():
    sys.path.insert(0, str(Path.cwd()))
    faulthandler.dump_traceback_later(STALL_SECONDS, exit=True)
    try:
        suite = unittest.defaultTestLoader.discover('tests')
        ProgressResult.total = suite.countTestCases()
        if not ProgressResult.total:
            raise SystemExit('Không tìm thấy bài kiểm thử. Dừng triển khai.')
        print(f'Có {ProgressResult.total} bài kiểm thử. Nếu một bước quá {STALL_SECONDS} giây, ERP sẽ ghi chẩn đoán và dừng.')
        result = unittest.TextTestRunner(resultclass=ProgressResult, verbosity=1, failfast=True, buffer=True).run(suite)
        if not result.wasSuccessful():
            for test, _ in result.errors + result.failures:
                print(f'Lỗi kiểm thử · {test.id()}')
            return 1
        return 0
    finally:
        faulthandler.cancel_dump_traceback_later()


if __name__ == '__main__':
    sys.exit(main())
