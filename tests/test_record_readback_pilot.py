from scripts.record_readback_pilot import RECEIPT_NAME, READER_SHA, RESULT_NAME, record


def test_readback_receipt_is_private_and_idempotent(tmp_path):
    root = tmp_path.resolve()
    root.chmod(0o700)
    source = root/RESULT_NAME
    source.write_text("readback_unverified_html exit=1\n")
    source.chmod(0o600)
    assert record(root,READER_SHA) == "requires_review"
    assert not (root/RECEIPT_NAME).exists()
    source.write_text("readback_verified exit=0\n")
    assert record(root,READER_SHA) == "recorded"
    receipt = root/RECEIPT_NAME
    assert receipt.stat().st_mode & 0o777 == 0o600
    state = receipt.read_bytes()
    assert b'"fiscal_effect": "none"' in state and b'"retry_create": false' in state
    assert record(root,READER_SHA) == "already_recorded"
    assert receipt.read_bytes() == state
    source.write_text("readback_verified exit=0\nextra\n")
    assert record(root,READER_SHA) == "requires_review"
