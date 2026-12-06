from app.tools.kernel_trace import kernel_trace_evidence


def test_kernel_evidence_excludes_contents_and_bounds_strings():
    evidence = kernel_trace_evidence({
        "pid": 0, "errno": 0, "boot_id": "b" * 200, "content": "private body",
        "content_b64": "private bytes", "session_id": "secret", "result": {"content": "private"},
        "receipt": {"pid": 5, "instance": 9, "handle": 3, "bytes_read": 75,
                    "content": "private body"},
    })
    assert evidence == {"pid": 0, "errno": 0, "boot_id": "b" * 160,
                        "worker_receipt": {"pid": 5, "instance": 9, "handle": 3, "bytes_read": 75}}


def test_legacy_or_malformed_evidence_has_no_invented_values():
    assert kernel_trace_evidence({}) == {}
    assert kernel_trace_evidence({"pid": None, "instance": [], "domain_id": {"fake": 1}, "receipt": None}) == {}
