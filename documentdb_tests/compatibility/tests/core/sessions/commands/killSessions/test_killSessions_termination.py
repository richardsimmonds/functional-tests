"""Integration tests for killSessions session termination behavior."""

from __future__ import annotations

import pytest

from documentdb_tests.framework.assertions import (
    assertResult,
    assertSuccessPartial,
)
from documentdb_tests.framework.error_codes import (
    CURSOR_NOT_FOUND_ERROR,
    NO_SUCH_TRANSACTION_ERROR,
)
from documentdb_tests.framework.executor import execute_admin_command, execute_command
from documentdb_tests.framework.property_checks import Eq

pytestmark = pytest.mark.admin


# Property [Kill Specific Session]: killSessions with an explicit session id
# succeeds and returns ok.
def test_killSessions_specific_session_returns_ok(collection):
    """Test killSessions with an explicit session id returns ok."""
    client = collection.database.client
    session = client.start_session()
    try:
        result = execute_admin_command(collection, {"killSessions": [session.session_id]})
        assertSuccessPartial(
            result,
            {"ok": 1.0},
            msg="killSessions should succeed for an explicit session id",
        )
    finally:
        session.end_session()


# Property [Cursor Invalidation]: killing a session invalidates cursors opened
# within that session; a subsequent getMore fails with CursorNotFound.
def test_killSessions_invalidates_session_cursor(collection):
    """Test getMore fails with CursorNotFound after the cursor's session is killed."""
    collection.insert_many([{"_id": i} for i in range(10)])
    client = collection.database.client
    session = client.start_session()
    try:
        find_result = execute_command(
            collection, {"find": collection.name, "batchSize": 2}, session=session
        )
        cursor_id = find_result["cursor"]["id"]
        execute_admin_command(collection, {"killSessions": [session.session_id]})
        result = execute_command(
            collection,
            {"getMore": cursor_id, "collection": collection.name},
            session=session,
        )
        assertResult(
            result,
            error_code=CURSOR_NOT_FOUND_ERROR,
            msg="getMore should fail with CursorNotFound after its session is killed",
            raw_res=True,
        )
    finally:
        session.end_session()


# Property [Session Isolation]: killing one session does not affect cursors
# owned by a different session.
def test_killSessions_does_not_affect_other_sessions(collection):
    """Test getMore succeeds on a session that was not killed."""
    collection.insert_many([{"_id": i} for i in range(10)])
    client = collection.database.client
    session_a = client.start_session()
    session_b = client.start_session()
    try:
        find_result = execute_command(
            collection, {"find": collection.name, "batchSize": 2}, session=session_a
        )
        cursor_id = find_result["cursor"]["id"]
        execute_admin_command(collection, {"killSessions": [session_b.session_id]})
        result = execute_command(
            collection,
            {"getMore": cursor_id, "collection": collection.name},
            session=session_a,
        )
        assertResult(
            result,
            expected={"ok": Eq(1.0)},
            msg="getMore should succeed when a different session is killed",
            raw_res=True,
        )
    finally:
        session_a.end_session()
        session_b.end_session()


# Property [Transaction Abort]: killing a session aborts its open transaction;
# a subsequent commit fails with NoSuchTransaction.
@pytest.mark.transactions
@pytest.mark.replica_set
def test_killSessions_aborts_open_transaction(collection):
    """Test commitTransaction fails with NoSuchTransaction after its session is killed."""
    client = collection.database.client
    session = client.start_session()
    try:
        session.start_transaction()
        collection.insert_one({"a": 1}, session=session)
        execute_admin_command(collection, {"killSessions": [session.session_id]})
        try:
            session.commit_transaction()
            commit_result = {"ok": 1.0}
        except Exception as e:  # noqa: BLE001 - server error surfaced as result
            commit_result = e
        assertResult(
            commit_result,
            error_code=NO_SUCH_TRANSACTION_ERROR,
            msg="commitTransaction should fail with NoSuchTransaction after its session is killed",
            raw_res=True,
        )
    finally:
        session.end_session()
