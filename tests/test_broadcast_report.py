import pytest

from reqbot.handlers.broadcast import Broadcast


@pytest.mark.parametrize(
    "error, kind",
    [
        ("403: Forbidden: bot was blocked by the user", "blocked"),
        ("403: Forbidden: user is deactivated", "deleted"),
        ("400: Bad Request: chat not found", "not_started"),
        ("403: Forbidden: bot can't initiate conversation with a user", "not_started"),
        ("0: Network error (ClientConnectorError)", "failed"),
    ],
)
def test_failures_are_classified(error, kind):
    state = Broadcast(total=10)
    assert state.record_failure(error) == kind
    assert getattr(state, kind) == 1
    assert state.errors[error] == 1


def test_progress_report_while_running():
    state = Broadcast(total=10, done=5, delivered=5)
    text = state.report()
    assert "Broadcasting" in text
    assert "50%" in text
    assert "ETA" in text


def test_final_report_lists_errors_and_cleanup():
    state = Broadcast(total=2, done=2, delivered=1, finished=True, removed=1)
    state.record_failure("403: Forbidden: bot was blocked by the user")
    text = state.report()
    assert "Broadcast completed" in text
    assert "Removed 1 unreachable" in text
    assert "bot was blocked by the user" in text
    assert "ETA" not in text


def test_cancelled_report():
    state = Broadcast(total=4, done=1, finished=True, cancelled=True)
    assert "cancelled" in state.report()


def test_percent_never_exceeds_100_when_users_join_mid_broadcast():
    state = Broadcast(total=2, done=3)
    assert "100%" in state.report()


def test_error_text_is_escaped():
    state = Broadcast(total=1, done=1, finished=True)
    state.record_failure("400: <bad>")
    assert "&lt;bad&gt;" in state.report()
