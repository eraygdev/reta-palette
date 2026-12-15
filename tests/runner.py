from __future__ import annotations

import os
import sys
import time
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

USE_COLOR = "NO_COLOR" not in os.environ
GREEN = "\033[1;32m" if USE_COLOR else ""
RED = "\033[1;31m" if USE_COLOR else ""
YELLOW = "\033[1;33m" if USE_COLOR else ""
DIM = "\033[2m" if USE_COLOR else ""
RESET = "\033[0m" if USE_COLOR else ""

ACRONYM_MAP = {
    "css": "CSS",
    "crud": "CRUD",
    "png": "PNG",
    "http": "HTTP",
}


def _format_description(test: unittest.TestCase) -> str:
    custom = test.shortDescription()
    if custom:
        return custom
    method_name = getattr(test, "_testMethodName", str(test))
    words = method_name.removeprefix("test_").split("_")
    formatted = [ACRONYM_MAP.get(word.lower(), word) for word in words if word]
    if not formatted:
        return method_name
    formatted[0] = formatted[0][0].upper() + formatted[0][1:]
    return " ".join(formatted)


class ColorTestResult(unittest.TestResult):
    """Minimal colored result printing status first without file paths."""

    def addSuccess(self, test: unittest.TestCase) -> None:
        super().addSuccess(test)
        print(f"{GREEN}PASS{RESET}  {_format_description(test)}")

    def addFailure(self, test: unittest.TestCase, err: object) -> None:
        super().addFailure(test, err)  # type: ignore[arg-type]
        print(f"{RED}FAIL{RESET}  {_format_description(test)}")

    def addError(self, test: unittest.TestCase, err: object) -> None:
        super().addError(test, err)  # type: ignore[arg-type]
        print(f"{RED}FAIL{RESET}  {_format_description(test)}")

    def addSkip(self, test: unittest.TestCase, reason: str) -> None:
        super().addSkip(test, reason)
        print(f"{YELLOW}SKIP{RESET}  {_format_description(test)} {DIM}({reason}){RESET}")

    def addSubTest(
        self, test: unittest.TestCase, subtest: unittest.TestCase, err: object
    ) -> None:
        super().addSubTest(test, subtest, err)  # type: ignore[arg-type]
        if err is not None:
            print(f"{RED}FAIL{RESET}  {_format_description(test)}")


def main() -> int:
    """Discover and run unit tests with colored summary."""
    start = time.monotonic()
    tests_dir = Path(__file__).resolve().parent
    suite = unittest.defaultTestLoader.discover(
        start_dir=str(tests_dir),
        pattern="test_*.py",
        top_level_dir=str(tests_dir),
    )
    result = ColorTestResult()
    suite.run(result)
    elapsed = time.monotonic() - start

    failures = list(result.failures) + list(result.errors)
    if failures:
        print()
        for failed_test, trace_text in failures:
            print(f"{RED}--- {_format_description(failed_test)} ---{RESET}")
            print(trace_text.rstrip())

    passed = result.testsRun - len(failures) - len(result.skipped)
    summary_color = RED if failures else GREEN
    print(
        f"\n{summary_color}{passed} passed, {len(failures)} failed{RESET} "
        f"{DIM}({elapsed:.2f}s){RESET}"
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())