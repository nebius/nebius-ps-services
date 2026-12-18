"""Public projections cannot mint a transaction participant or its current facts."""

import pytest

from ai_support.agents.duty_assignment_records import (
    CurrentDutyAssignment,
    read_current_duty_assignment,
)
from ai_support.agents.duty_policy import DutyPolicyError


@pytest.mark.parametrize("value", [None, {}, object(), {"current": True}])
def test_public_authority_refused_without_io(value):
    with pytest.raises(DutyPolicyError):
        read_current_duty_assignment(value, "root")


def test_current_fact_constructor_rejects_public_issuer():
    with pytest.raises(DutyPolicyError):
        CurrentDutyAssignment(object(), b"{}", None)
