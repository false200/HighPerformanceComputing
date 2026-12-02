from lattice.protocol.messages import MessageType, decode, encode, make


def test_roundtrip():
    msg = make(MessageType.JOB_SUBMIT, kernel="heat2d", chunks=4)
    raw = encode(msg)
    back = decode(raw)
    assert back["type"] == "JOB_SUBMIT"
    assert back["chunks"] == 4
