from __future__ import annotations

import base64
import hashlib
import struct

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


def compute_wecom_signature(token: str, timestamp: str, nonce: str, encrypted: str) -> str:
    items = sorted([token, timestamp, nonce, encrypted])
    return hashlib.sha1("".join(items).encode("utf-8")).hexdigest()


def verify_and_decrypt_wecom_echostr(
    token: str,
    encoding_aes_key: str,
    corp_id: str,
    msg_signature: str,
    timestamp: str,
    nonce: str,
    echostr: str,
) -> str:
    """
    Verify WeCom callback signature and decrypt AES-256-CBC `echostr` per official spec.
    Allows saving WeCom Receive Message Server URL using a raw public IP (no ICP domain needed).
    """
    expected_sig = compute_wecom_signature(token, timestamp, nonce, echostr)
    if expected_sig != msg_signature:
        raise ValueError("Invalid WeCom msg_signature")

    aes_key = base64.b64decode(encoding_aes_key + "=")
    if len(aes_key) != 32:
        raise ValueError("WECOM_ENCODING_AES_KEY must decode to 32 bytes (43 base64 chars)")

    cipher = Cipher(algorithms.AES(aes_key), modes.CBC(aes_key[:16]))
    decryptor = cipher.decryptor()
    raw = decryptor.update(base64.b64decode(echostr)) + decryptor.finalize()

    pad = raw[-1]
    if pad < 1 or pad > 32:
        raise ValueError("Invalid PKCS#7 padding in WeCom echostr")
    unpadded = raw[:-pad]

    # Layout: 16-byte random prefix + 4-byte big-endian message length + message + corp_id
    content = unpadded[16:]
    msg_len = struct.unpack("!I", content[:4])[0]
    msg_bytes = content[4 : 4 + msg_len]
    received_corp_id = content[4 + msg_len :].decode("utf-8")

    if corp_id and received_corp_id != corp_id:
        raise ValueError(f"CorpId mismatch: expected {corp_id}, got {received_corp_id}")

    return msg_bytes.decode("utf-8")
