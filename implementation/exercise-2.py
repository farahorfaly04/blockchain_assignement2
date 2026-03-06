#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

from btc_testnet import API_BASE_URL, BlockstreamClient, write_lines


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Look up testnet3 UTXOs for a public address and write exercise02 output."
    )
    parser.add_argument("address", help="The public testnet3 address to inspect.")
    parser.add_argument(
        "--txid",
        help="Optional funding txid. If omitted, the script expects the address to have exactly one UTXO.",
    )
    parser.add_argument(
        "--output-file",
        type=Path,
        default=Path("submissions/exercise02.txt"),
        help="Where to write the assignment submission text.",
    )
    parser.add_argument(
        "--api-base",
        default=API_BASE_URL,
        help="Blockstream-compatible API base URL.",
    )
    return parser.parse_args()


def pick_utxo(utxos: list[dict], txid: str | None) -> dict:
    if txid is not None:
        for utxo in utxos:
            if utxo["txid"] == txid:
                return utxo
        raise ValueError(f"txid {txid} was not found in the current address UTXO set.")

    if len(utxos) != 1:
        raise ValueError(
            "Expected exactly one UTXO for this address. Pass --txid to select a specific funding transaction."
        )
    return utxos[0]


def find_matching_output(tx_data: dict, address: str) -> dict:
    for output in tx_data.get("vout", []):
        if output.get("scriptpubkey_address") == address:
            return output
    raise ValueError(f"tx does not contain an output for address {address}.")


def main() -> None:
    args = parse_args()
    client = BlockstreamClient(base_url=args.api_base)
    if args.txid is not None:
        tx_data = client.transaction(args.txid)
        matching_output = find_matching_output(tx_data, args.address)
        reported_txid = args.txid
        reported_value = int(matching_output["value"])
        confirmed = bool(tx_data["status"].get("confirmed", False))
    else:
        utxos = client.address_utxos(args.address)
        if not utxos:
            raise SystemExit(
                "No current UTXOs found for the supplied address. Pass --txid to inspect a specific funding transaction."
            )

        utxo = pick_utxo(utxos, args.txid)
        reported_txid = utxo["txid"]
        reported_value = int(utxo["value"])
        confirmed = bool(utxo["status"].get("confirmed", False))

    write_lines(
        args.output_file,
        [
            f"Public address: {args.address}",
            f"Funding txid: {reported_txid}",
            f"Amount received (sats): {reported_value}",
            f"Confirmed: {'yes' if confirmed else 'no'}",
        ],
    )

    print(f"Submission written to {args.output_file}")
    print(f"Funding txid: {reported_txid}")
    print(f"Amount received: {reported_value} sats")
    print(f"Confirmed: {'yes' if confirmed else 'no'}")


if __name__ == "__main__":
    main()
