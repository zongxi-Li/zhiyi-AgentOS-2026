"""Execution-value builders for offline tests that exercise semantic guards."""
import hashlib
import json


def replace_tool_payload(store, run_id, key, payload):
    """Change an existing inline body without breaking storage integrity first."""
    reference = "tool:" + hashlib.sha256((run_id + ":" + key).encode()).hexdigest()
    encoded = json.dumps(payload)
    data = encoded.encode("utf-8")
    with store._connection:
        body = store._connection.execute(
            "UPDATE execution_values SET payload_json=? WHERE reference=? AND run_id=?",
            (encoded, reference, run_id),
        )
        assert body.rowcount == 1, "fixture requires an existing tool value owned by this Run"
        metadata = store._connection.execute(
            "UPDATE execution_value_storage SET byte_length=?,checksum=?,content_ref=NULL WHERE reference=? AND run_id=?",
            (len(data), hashlib.sha256(data).hexdigest(), reference, run_id),
        )
        assert metadata.rowcount == 1, "fixture requires the tool value's storage metadata"


def clear_run_values(store, run_id):
    """Reset fixture bodies and their metadata; keep execution/commit history."""
    with store._connection:
        store._connection.execute(
            "DELETE FROM execution_value_files WHERE reference IN "
            "(SELECT reference FROM execution_value_storage WHERE run_id=?)", (run_id,),
        )
        store._connection.execute("DELETE FROM execution_value_storage WHERE run_id=?", (run_id,))
        store._connection.execute("DELETE FROM execution_values WHERE run_id=?", (run_id,))


def seed_memory_input(store, run, node, *, with_record=False):
    from components.executor.memory_input import frozen_memory_policy, normalize_memory_policy

    policy = normalize_memory_policy(run.get_step(node.step_id).input)
    records = ([{"memoryId": "prior-finding", "memoryType": "episodic", "scope": run.run_id,
        "content": {"finding": "previously verified dependency"}, "createdAt": "2026-11-16T00:00:00Z"}]
        if with_record else [])
    snapshot = {"schemaVersion": 1,
        "identity": {"runId": run.run_id, "stepId": node.step_id,
            "attemptId": node.attempt_id, "commitId": node.operation_id},
        "policy": frozen_memory_policy(policy), "records": records,
        "retrievalEvent": {"scope": run.run_id, "mode": "bm25", "budget": policy["tokenBudget"],
            "hitRefs": [record["memoryId"] for record in records]} if policy["read"] else None}
    reference = store.put_tool_value(run_id=run.run_id, step_id=node.step_id,
        key=node.operation_id + ":memory-retrieval", payload=snapshot)
    return reference, snapshot
