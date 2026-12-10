import hashlib

from btc.helpers.constants import BASE58_ALPHABET


def hash160(s):
    return hashlib.new("ripemd160", hashlib.sha256(s).digest()).digest()


def sha256(s):
    return hashlib.sha256(s).digest()


def double_sha256(s):
    return sha256(sha256(s))


def little_endian_to_int(b: bytes):
    return int.from_bytes(b, "little")


def int_to_little_endians(n: int, length: int):
    return n.to_bytes(length, "little")
