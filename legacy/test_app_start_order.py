"""
test_app_start_order.py — the app's start-up code never reads one of its own values before it has set it.

    python legacy/test_app_start_order.py

Build 9 closed on a Mac within a second of every start (2026-12-27): the new permission code in
SlideQueueApp.__init__ read self._agent_mode nine lines before the line that sets it. It sat inside "if MAC:",
so no test on the PC ran it, and the Mac tests never start the whole app. This reads __init__ itself, line by
line, whatever system the test runs on.

  S1  In SlideQueueApp.__init__, every self.<name> that __init__ sets is set before the first line that reads
      it. Code that only runs later (a lambda, a nested function) does not count as reading.
"""
from __future__ import annotations

import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from testkit import run_tests  # noqa: E402


def read_before_set(source: str, cls: str = "SlideQueueApp") -> list:
    """[(name, line read, line set)] for each self.<name> that <cls>.__init__ reads before it sets it."""
    tree = ast.parse(source)
    init = next(f for c in tree.body if isinstance(c, ast.ClassDef) and c.name == cls
                for f in c.body if isinstance(f, ast.FunctionDef) and f.name == "__init__")
    sets, reads = {}, {}

    def walk(node):
        if isinstance(node, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef)) and node is not init:
            return                                        # runs later, when everything is set
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self"):
            book = sets if isinstance(node.ctx, ast.Store) else reads
            book.setdefault(node.attr, node.lineno)
        for child in ast.iter_child_nodes(node):
            walk(child)

    walk(init)
    return sorted((name, reads[name], line) for name, line in sets.items()
                  if name in reads and reads[name] < line)


def test_s1_nothing_is_read_before_it_is_set():
    with open(os.path.join(HERE, "main.py"), encoding="utf-8") as f:
        early = read_before_set(f.read())
    assert early == [], "read before it is set in SlideQueueApp.__init__ (name, read at, set at): %s" % early


def test_s1_the_check_itself_sees_such_a_line():
    src = ("class SlideQueueApp:\n"
           "    def __init__(self):\n"
           "        self.a = 1\n"
           "        later = lambda: self.c\n"
           "        if self.a and not self.b:\n"
           "            pass\n"
           "        self.b = 2\n"
           "        self.c = 3\n")
    assert read_before_set(src) == [("b", 5, 7)], read_before_set(src)


if __name__ == "__main__":
    run_tests(globals(), sys.argv[1:], "APP-START-ORDER")
