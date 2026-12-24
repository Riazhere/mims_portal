import json


IMPORT_CHUNK_CHARS = 400_000


def serialize_import(payload):
    serialized = json.dumps(payload, separators=(",", ":"), ensure_ascii=True)
    return [
        serialized[start:start + IMPORT_CHUNK_CHARS]
        for start in range(0, len(serialized), IMPORT_CHUNK_CHARS)
    ]


def deserialize_import(chunks):
    if not chunks:
        raise ValueError("An import must contain at least one chunk.")
    return json.loads("".join(chunks))
