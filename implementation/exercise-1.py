#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

from btc_testnet import (
    derive_wallet,
    generate_mnemonic,
    save_wallet_snapshot,
    write_lines,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a Bitcoin testnet3 BIP44/P2PKH wallet and write exercise01 output."
    )
    parser.add_argument("--words", type=int, default=12, choices=(12, 24))
    parser.add_argument("--count", type=int, default=5, help="Number of receive addresses to derive.")
    parser.add_argument(
        "--output-file",
        type=Path,
        default=Path("submissions/exercise01.txt"),
        help="Where to write the assignment submission text.",
    )
    parser.add_argument(
        "--wallet-file",
        type=Path,
        help="Optional JSON file to save the mnemonic and derived addresses for later exercises.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    wallet = derive_wallet(generate_mnemonic(args.words), address_count=args.count)

    submission_lines = [wallet.derivation_path_template]
    submission_lines.extend(entry.address for entry in wallet.addresses)
    write_lines(args.output_file, submission_lines)

    if args.wallet_file is not None:
        save_wallet_snapshot(wallet, args.wallet_file)

    print(f"Submission written to {args.output_file}")
    if args.wallet_file is not None:
        print(f"Wallet snapshot written to {args.wallet_file}")
    print("Receive addresses:")
    for entry in wallet.addresses:
        print(f"{entry.path} -> {entry.address}")


if __name__ == "__main__":
    main()
