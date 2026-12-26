"""Collected only when named: test_shorttmp runs it with
SESSIONMAIL_TEST_SHORT_DIR=/sm-probe set, to see the runner's value reach a
test after conftest's autouse `hermetic` fixture."""
import os


def test_the_override_reaches_a_test():
    assert os.environ.get("SESSIONMAIL_TEST_SHORT_DIR") == "/sm-probe"
