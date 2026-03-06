from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import requests
from bip_utils import (
    Bip39MnemonicGenerator,
    Bip39SeedGenerator,
    Bip39WordsNum,
    Bip44,
    Bip44Changes,
    Bip44Coins,
    P2PKHAddrDecoder,
)
from coincurve import PrivateKey

API_BASE_URL = "https://blockstream.info/testnet/api"
DERIVATION_PATH_TEMPLATE = "m/44'/1'/0'/0/i"
P2PKH_TESTNET_NET_VER = b"\x6f"
SIGHASH_ALL = 0x01
DUST_LIMIT = 546


@dataclass(frozen=True)
class DerivedAddress:
    index: int
    path: str
    address: str
    public_key_bytes: bytes
    private_key_bytes: bytes
    wif: str


@dataclass(frozen=True)
class WalletSnapshot:
    mnemonic: str
    derivation_path_template: str
    addresses: list[DerivedAddress]


@dataclass(frozen=True)
class Utxo:
    txid: str
    vout: int
    value: int
    confirmed: bool
    address: str
    path: str
    public_key_bytes: bytes
    private_key_bytes: bytes
    script_pub_key: bytes


@dataclass(frozen=True)
class TxOutput:
    value: int
    address: str
    script_pub_key: bytes


class BlockstreamClient:
    def __init__(self, base_url: str = API_BASE_URL, timeout: int = 20) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()

    def _url(self, path: str) -> str:
        return f"{self.base_url}/{path.lstrip('/')}"

    def address_utxos(self, address: str) -> list[dict]:
        response = self.session.get(self._url(f"address/{address}/utxo"), timeout=self.timeout)
        response.raise_for_status()
        return response.json()

    def transaction(self, txid: str) -> dict:
        response = self.session.get(self._url(f"tx/{txid}"), timeout=self.timeout)
        response.raise_for_status()
        return response.json()

    def wait_for_transaction(
        self,
        txid: str,
        retries: int = 6,
        delay_seconds: float = 2.0,
    ) -> dict | None:
        for attempt in range(retries):
            try:
                return self.transaction(txid)
            except requests.HTTPError as exc:
                status_code = exc.response.status_code if exc.response is not None else None
                if status_code != 404 or attempt == retries - 1:
                    raise
                time.sleep(delay_seconds)
        return None

    def transaction_hex(self, txid: str) -> str:
        response = self.session.get(self._url(f"tx/{txid}/hex"), timeout=self.timeout)
        response.raise_for_status()
        return response.text.strip()

    def broadcast(self, raw_tx_hex: str) -> str:
        response = self.session.post(
            self._url("tx"),
            data=raw_tx_hex,
            headers={"Content-Type": "text/plain"},
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.text.strip()


def generate_mnemonic(words: int = 12) -> str:
    if words == 12:
        return str(Bip39MnemonicGenerator().FromWordsNumber(Bip39WordsNum.WORDS_NUM_12))
    if words == 24:
        return str(Bip39MnemonicGenerator().FromWordsNumber(Bip39WordsNum.WORDS_NUM_24))
    raise ValueError("BIP39 mnemonic length must be 12 or 24 words.")


def derive_wallet(mnemonic: str, address_count: int = 5) -> WalletSnapshot:
    seed_bytes = Bip39SeedGenerator(mnemonic).Generate()
    chain = (
        Bip44.FromSeed(seed_bytes, Bip44Coins.BITCOIN_TESTNET)
        .Purpose()
        .Coin()
        .Account(0)
        .Change(Bip44Changes.CHAIN_EXT)
    )

    addresses: list[DerivedAddress] = []
    for index in range(address_count):
        node = chain.AddressIndex(index)
        addresses.append(
            DerivedAddress(
                index=index,
                path=f"m/44'/1'/0'/0/{index}",
                address=node.PublicKey().ToAddress(),
                public_key_bytes=node.PublicKey().RawCompressed().ToBytes(),
                private_key_bytes=node.PrivateKey().Raw().ToBytes(),
                wif=node.PrivateKey().ToWif(),
            )
        )

    return WalletSnapshot(
        mnemonic=mnemonic,
        derivation_path_template=DERIVATION_PATH_TEMPLATE,
        addresses=addresses,
    )


def save_wallet_snapshot(wallet: WalletSnapshot, wallet_path: Path) -> None:
    payload = {
        "mnemonic": wallet.mnemonic,
        "derivation_path_template": wallet.derivation_path_template,
        "address_count": len(wallet.addresses),
        "addresses": [
            {
                "index": entry.index,
                "path": entry.path,
                "address": entry.address,
            }
            for entry in wallet.addresses
        ],
    }
    wallet_path.parent.mkdir(parents=True, exist_ok=True)
    wallet_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def load_wallet_snapshot(wallet_path: Path) -> WalletSnapshot:
    payload = json.loads(wallet_path.read_text(encoding="utf-8"))
    address_count = max(int(payload.get("address_count", 5)), 5)
    wallet = derive_wallet(payload["mnemonic"], address_count=address_count)

    saved_addresses = payload.get("addresses", [])
    if saved_addresses:
        saved_map = {int(item["index"]): item["address"] for item in saved_addresses}
        for entry in wallet.addresses:
            expected = saved_map.get(entry.index)
            if expected is not None and expected != entry.address:
                raise ValueError(
                    f"Derived address mismatch for index {entry.index}: "
                    f"expected {expected}, got {entry.address}."
                )

    return wallet


def write_lines(output_path: Path, lines: Iterable[str]) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def address_to_script_pub_key(address: str) -> bytes:
    pubkey_hash = P2PKHAddrDecoder.DecodeAddr(address, net_ver=P2PKH_TESTNET_NET_VER)
    return b"\x76\xa9\x14" + pubkey_hash + b"\x88\xac"


def fetch_wallet_utxos(
    client: BlockstreamClient,
    wallet: WalletSnapshot,
    allow_unconfirmed: bool = False,
) -> list[Utxo]:
    utxos: list[Utxo] = []
    for entry in wallet.addresses:
        for item in client.address_utxos(entry.address):
            confirmed = bool(item["status"].get("confirmed", False))
            if confirmed or allow_unconfirmed:
                utxos.append(
                    Utxo(
                        txid=item["txid"],
                        vout=int(item["vout"]),
                        value=int(item["value"]),
                        confirmed=confirmed,
                        address=entry.address,
                        path=entry.path,
                        public_key_bytes=entry.public_key_bytes,
                        private_key_bytes=entry.private_key_bytes,
                        script_pub_key=address_to_script_pub_key(entry.address),
                    )
                )
    return utxos


def select_utxos(utxos: list[Utxo], target_value: int) -> list[Utxo]:
    ordered = sorted(utxos, key=lambda item: (not item.confirmed, -item.value))
    selected: list[Utxo] = []
    running_total = 0
    for utxo in ordered:
        selected.append(utxo)
        running_total += utxo.value
        if running_total >= target_value:
            return selected

    raise ValueError(
        f"Not enough funds. Need {target_value} sats but only found {running_total} sats."
    )


def build_outputs(
    recipient_address: str,
    amount_sats: int,
    fee_sats: int,
    selected_utxos: list[Utxo],
    change_address: str,
) -> tuple[list[TxOutput], int]:
    input_total = sum(utxo.value for utxo in selected_utxos)
    change = input_total - amount_sats - fee_sats
    if change < 0:
        raise ValueError("Input value does not cover amount plus fee.")

    outputs = [
        TxOutput(
            value=amount_sats,
            address=recipient_address,
            script_pub_key=address_to_script_pub_key(recipient_address),
        )
    ]

    actual_fee = fee_sats
    if change >= DUST_LIMIT:
        outputs.append(
            TxOutput(
                value=change,
                address=change_address,
                script_pub_key=address_to_script_pub_key(change_address),
            )
        )
    elif change > 0:
        actual_fee += change

    return outputs, actual_fee


def encode_varint(value: int) -> bytes:
    if value < 0xFD:
        return value.to_bytes(1, "little")
    if value <= 0xFFFF:
        return b"\xfd" + value.to_bytes(2, "little")
    if value <= 0xFFFFFFFF:
        return b"\xfe" + value.to_bytes(4, "little")
    return b"\xff" + value.to_bytes(8, "little")


def encode_pushdata(data: bytes) -> bytes:
    length = len(data)
    if length < 0x4C:
        return bytes([length]) + data
    if length <= 0xFF:
        return b"\x4c" + bytes([length]) + data
    if length <= 0xFFFF:
        return b"\x4d" + length.to_bytes(2, "little") + data
    return b"\x4e" + length.to_bytes(4, "little") + data


def double_sha256(payload: bytes) -> bytes:
    import hashlib

    return hashlib.sha256(hashlib.sha256(payload).digest()).digest()


def serialize_input(txid: str, vout: int, script_sig: bytes, sequence: int = 0xFFFFFFFF) -> bytes:
    return (
        bytes.fromhex(txid)[::-1]
        + vout.to_bytes(4, "little")
        + encode_varint(len(script_sig))
        + script_sig
        + sequence.to_bytes(4, "little")
    )


def serialize_output(output: TxOutput) -> bytes:
    return (
        output.value.to_bytes(8, "little")
        + encode_varint(len(output.script_pub_key))
        + output.script_pub_key
    )


def serialize_transaction(
    inputs: list[Utxo],
    outputs: list[TxOutput],
    script_sigs: list[bytes],
    version: int = 1,
    locktime: int = 0,
) -> bytes:
    payload = [version.to_bytes(4, "little"), encode_varint(len(inputs))]
    payload.extend(
        serialize_input(utxo.txid, utxo.vout, script_sigs[index])
        for index, utxo in enumerate(inputs)
    )
    payload.append(encode_varint(len(outputs)))
    payload.extend(serialize_output(output) for output in outputs)
    payload.append(locktime.to_bytes(4, "little"))
    return b"".join(payload)


def signature_hash(
    inputs: list[Utxo],
    outputs: list[TxOutput],
    input_index: int,
    version: int = 1,
    locktime: int = 0,
) -> bytes:
    script_sigs = [
        utxo.script_pub_key if index == input_index else b""
        for index, utxo in enumerate(inputs)
    ]
    preimage = serialize_transaction(inputs, outputs, script_sigs, version=version, locktime=locktime)
    return double_sha256(preimage + SIGHASH_ALL.to_bytes(4, "little"))


def sign_transaction(
    inputs: list[Utxo],
    outputs: list[TxOutput],
    version: int = 1,
    locktime: int = 0,
) -> tuple[str, str]:
    script_sigs: list[bytes] = []
    for index, utxo in enumerate(inputs):
        digest = signature_hash(inputs, outputs, index, version=version, locktime=locktime)
        signature = PrivateKey(utxo.private_key_bytes).sign(digest, hasher=None) + bytes([SIGHASH_ALL])
        script_sig = encode_pushdata(signature) + encode_pushdata(utxo.public_key_bytes)
        script_sigs.append(script_sig)

    raw_tx = serialize_transaction(inputs, outputs, script_sigs, version=version, locktime=locktime)
    txid = double_sha256(raw_tx)[::-1].hex()
    return raw_tx.hex(), txid
