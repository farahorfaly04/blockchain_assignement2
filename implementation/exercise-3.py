#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

import requests

from btc_testnet import (
    API_BASE_URL,
    BlockstreamClient,
    build_outputs,
    fetch_wallet_utxos,
    load_wallet_snapshot,
    select_utxos,
    sign_transaction,
    write_lines,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Spend a funded testnet3 P2PKH UTXO from wallet A to wallet B."
    )
    parser.add_argument(
        "--sender-wallet",
        required=True,
        type=Path,
        help="JSON wallet snapshot for wallet A.",
    )
    parser.add_argument(
        "--recipient-wallet",
        type=Path,
        help="Optional JSON wallet snapshot for wallet B.",
    )
    parser.add_argument(
        "--recipient-address",
        help="Recipient public address. Use this or --recipient-wallet.",
    )
    parser.add_argument(
        "--recipient-index",
        type=int,
        default=0,
        help="Address index to use from the recipient wallet snapshot.",
    )
    parser.add_argument("--amount-sats", required=True, type=int)
    parser.add_argument("--fee-sats", required=True, type=int)
    parser.add_argument(
        "--output-file",
        type=Path,
        default=Path("submissions/exercise03.txt"),
        help="Where to write the assignment submission text after broadcast.",
    )
    parser.add_argument(
        "--api-base",
        default=API_BASE_URL,
        help="Blockstream-compatible API base URL.",
    )
    parser.add_argument(
        "--allow-unconfirmed",
        action="store_true",
        help="Allow spending unconfirmed UTXOs if no confirmed funds are available.",
    )
    parser.add_argument(
        "--broadcast",
        action="store_true",
        help="Actually broadcast the signed transaction. Without this flag, the script performs a dry run.",
    )
    return parser.parse_args()


def resolve_recipient_address(args: argparse.Namespace) -> str:
    if args.recipient_address:
        return args.recipient_address

    if args.recipient_wallet:
        wallet = load_wallet_snapshot(args.recipient_wallet)
        try:
            return wallet.addresses[args.recipient_index].address
        except IndexError as exc:
            raise ValueError("Recipient index is outside the derived address range.") from exc

    raise ValueError("Pass either --recipient-address or --recipient-wallet.")


def main() -> None:
    args = parse_args()
    sender_wallet = load_wallet_snapshot(args.sender_wallet)
    recipient_address = resolve_recipient_address(args)
    client = BlockstreamClient(base_url=args.api_base)

    available_utxos = fetch_wallet_utxos(
        client,
        sender_wallet,
        allow_unconfirmed=args.allow_unconfirmed,
    )
    if not available_utxos:
        raise SystemExit("No spendable UTXOs were found for the sender wallet.")

    selected_utxos = select_utxos(available_utxos, args.amount_sats + args.fee_sats)
    change_address = selected_utxos[0].address
    outputs, actual_fee = build_outputs(
        recipient_address=recipient_address,
        amount_sats=args.amount_sats,
        fee_sats=args.fee_sats,
        selected_utxos=selected_utxos,
        change_address=change_address,
    )
    raw_tx_hex, local_txid = sign_transaction(selected_utxos, outputs)

    print(f"Selected {len(selected_utxos)} input(s)")
    print(f"Sender address: {selected_utxos[0].address}")
    print(f"Recipient address: {recipient_address}")
    print(f"Amount: {args.amount_sats} sats")
    print(f"Fee: {actual_fee} sats")
    print(f"Raw transaction hex: {raw_tx_hex}")
    print(f"Local txid: {local_txid}")

    if not args.broadcast:
        print("Dry run complete. Re-run with --broadcast to submit the transaction to testnet3.")
        return

    broadcast_txid = client.broadcast(raw_tx_hex)
    write_lines(
        args.output_file,
        [
            f"Sender public address: {selected_utxos[0].address}",
            f"Recipient public address: {recipient_address}",
            f"Amount sent (sats): {args.amount_sats}",
            f"Fee (sats): {actual_fee}",
            f"Broadcast txid: {broadcast_txid}",
        ],
    )

    try:
        client.wait_for_transaction(broadcast_txid)
    except requests.HTTPError as exc:
        status_code = exc.response.status_code if exc.response is not None else "unknown"
        print(
            "Broadcast returned a txid, but the explorer did not return it immediately "
            f"(HTTP {status_code}). Check the txid manually in a testnet explorer."
        )

    print(f"Broadcast txid: {broadcast_txid}")
    print(f"Submission written to {args.output_file}")


if __name__ == "__main__":
    main()
