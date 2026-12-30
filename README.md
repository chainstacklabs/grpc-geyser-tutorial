# Solana Yellowstone gRPC Geyser tutorial in Python

Stream live Solana data with the [Yellowstone gRPC Geyser plugin](https://github.com/rpcpool/yellowstone-grpc). The plugin runs inside a Solana node and pushes accounts, transactions, slots, and blocks to your client as the node processes them.

The repository has two parts:

- [`main.py`](main.py) prints new pump.fun tokens as they are created.
- [`learning-examples/`](learning-examples/) has one short script for each subscription type.

Video walkthrough: [Solana real-time streams with Yellowstone gRPC Geyser](https://youtu.be/ICBF1wdD-sM). It was published in Jul 2025, and the code has changed since then.

## Quick start

You need Python 3.13+, [uv](https://docs.astral.sh/uv/getting-started/installation/), and a Yellowstone gRPC endpoint for Solana mainnet.

1. Get an endpoint. On Chainstack, [create an account](https://console.chainstack.com/sign-up?utm_source=github&utm_medium=referral&utm_campaign=grpc-geyser-tutorial), deploy a Solana node, and install the [Yellowstone gRPC Geyser plugin](https://chainstack.com/marketplace/featured/yellowstone-grpc-geyser-plugin/?utm_source=github&utm_medium=referral&utm_campaign=grpc-geyser-tutorial). The plugin is a paid add-on, available from the Growth plan.

2. Install the project:

   ```bash
   git clone https://github.com/chainstacklabs/grpc-geyser-tutorial.git
   cd grpc-geyser-tutorial
   uv sync
   ```

3. Create a `.env` file with the endpoint and x-token from the **Yellowstone gRPC** section of your node's **Access and credentials** view:

   ```env
   GEYSER_ENDPOINT=yellowstone-solana-mainnet.core.chainstack.com:443
   GEYSER_API_TOKEN=YOUR_X_TOKEN
   ```

   Write the endpoint as `HOST:443`, without `https://`. The host above is for Chainstack Global Nodes and differs from your node's HTTPS host.

4. Run the monitor:

   ```bash
   uv run main.py
   ```

New tokens appear within seconds:

```text
🎯 New Pump.fun token detected!
Name: Example token | Symbol: EXAMPLE
Mint: <address>
Bonding curve: <address>
Associated bonding curve: <address>
Creator: <address>
User: <address>
Signature: <transaction signature>
```

## How `main.py` works

1. **Connect.** `create_geyser_channel` opens a TLS channel and sends your token as `x-token` metadata with every call. For a provider that uses basic authentication, set `AUTH_TYPE = "basic"`.
2. **Subscribe.** `create_subscription_request` asks for successful transactions that involve the pump.fun program. The `PROCESSED` commitment level is the fastest, but a processed transaction can still be dropped. Use `CONFIRMED` if you need certainty more than speed.
3. **Find launches.** `process_transaction` compares the first 8 bytes of each instruction, its [discriminator](https://github.com/chainstacklabs/pumpfun-bonkfun-bot/blob/main/cookbook/solana/anchor_calculate_discriminator.py), with pump.fun's `create_v2` and the older `create`.
4. **Decode.** `decode_create_instruction` reads the name, symbol, URI, and creator from the instruction data, and the mint and bonding curve from its accounts. The layout comes from the [pump.fun IDL](https://github.com/pump-fun/pump-public-docs/tree/main/idl).
5. **Reconnect.** `monitor_pump` reconnects 3 seconds after the stream ends. It doesn't replay what it missed. To add that, see [Recover missed slots](#recover-missed-slots).

Two details are easy to miss when you write your own decoder:

- **Accounts from lookup tables.** An instruction refers to its accounts by index, and that index can point past the keys in the message. The remaining keys are in the transaction metadata. `get_all_account_keys` joins both lists.
- **Inner instructions.** Another program can call pump.fun to create a token. Those calls are also in the metadata, and `get_all_instructions` includes them.

## Examples

Run any example from the repository root, for example `uv run learning-examples/slots_subscription.py`.

| Script | What it streams |
| --- | --- |
| [`slots_subscription.py`](learning-examples/slots_subscription.py) | New slots. The simplest way to test your connection |
| [`accounts_basic_filter.py`](learning-examples/accounts_basic_filter.py) | Changes to one account, a Raydium pool |
| [`accounts_advanced_filter.py`](learning-examples/accounts_advanced_filter.py) | Changes to all pump.fun bonding curves, filtered by owner and account type |
| [`transactions_basic_filter.py`](learning-examples/transactions_basic_filter.py) | Successful transactions that involve one account |
| [`transactions_advanced_filter.py`](learning-examples/transactions_advanced_filter.py) | Transactions that involve both Orca Whirlpools and Raydium, such as arbitrage |
| [`transaction_statuses_subscription.py`](learning-examples/transaction_statuses_subscription.py) | Transaction results, successful and failed, without the full transaction |
| [`blocks_subscription.py`](learning-examples/blocks_subscription.py) | Blocks with their pump.fun transactions |
| [`blocks_meta_subscription.py`](learning-examples/blocks_meta_subscription.py) | Block metadata only |
| [`entries_subscription.py`](learning-examples/entries_subscription.py) | Ledger entries. High volume, no filters |
| [`recover_missed_slots_with_from_slot.py`](learning-examples/recover_missed_slots_with_from_slot.py) | Recent slots replayed after a disconnect |
| [`meteora_dlmm_monitor.py`](learning-examples/meteora_dlmm_monitor.py) | Price changes in a Meteora DLMM pool, decoded from raw account data |

## Recover missed slots

Set `from_slot` in the subscription request to replay recent slots after a short disconnect. On Chainstack Global Nodes, plan for [about 100 slots](https://docs.chainstack.com/docs/yellowstone-grpc-geyser-plugin?utm_source=github&utm_medium=referral&utm_campaign=grpc-geyser-tutorial#replay-depth-with-from_slot), which is under a minute. Call `SubscribeReplayInfo` to get the oldest slot the server can replay. For older data, use JSON-RPC methods such as `getBlock`.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| `UNAVAILABLE: DNS resolution failed` | Remove `https://` from `GEYSER_ENDPOINT` |
| `UNAUTHENTICATED` with status 401 | Check the token and the host. The node's HTTPS host also returns this error |
| `OUT_OF_RANGE` | `from_slot` is older than the replay buffer. Use a more recent slot |
| Only pings, or no updates at all | The connection works, but nothing matches your filter yet. Try `slots_subscription.py` |

Chainstack also limits [streams and filters](https://docs.chainstack.com/docs/yellowstone-grpc-geyser-plugin?utm_source=github&utm_medium=referral&utm_campaign=grpc-geyser-tutorial#limits) for each account and request.

## Update the generated client

The client in `generated/` is built from the [Yellowstone proto files](https://github.com/rpcpool/yellowstone-grpc/tree/master/yellowstone-grpc-proto/proto) in `proto/`, currently v18.0.2. You only need this step to move to a newer version:

```bash
BASE=https://raw.githubusercontent.com/rpcpool/yellowstone-grpc/master/yellowstone-grpc-proto/proto
curl -fo proto/geyser.proto $BASE/geyser.proto
curl -fo proto/solana-storage.proto $BASE/solana-storage.proto

uv run python -m grpc_tools.protoc \
    --python_out=generated --grpc_python_out=generated --proto_path=proto \
    geyser.proto solana-storage.proto

# protoc writes absolute imports, but generated/ is a package and needs relative ones
perl -pi -e 's/^import (\w+_pb2)/from . import $1/; s/^from (solana_storage_pb2)/from .$1/' generated/geyser_pb2*.py
```

## Contributing

[`AGENTS.md`](AGENTS.md) lists the checks and conventions, for people and coding agents. The code is under the [Apache-2.0 license](LICENSE).
