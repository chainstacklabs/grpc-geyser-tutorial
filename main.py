import asyncio
import os
import struct
import base58
import grpc
from dotenv import load_dotenv
from generated import geyser_pb2, geyser_pb2_grpc
from solders.pubkey import Pubkey

load_dotenv()

GEYSER_ENDPOINT = os.getenv("GEYSER_ENDPOINT")
GEYSER_API_TOKEN = os.getenv("GEYSER_API_TOKEN")
AUTH_TYPE = "x-token"  # or "basic"

PUMP_PROGRAM_ID = Pubkey.from_string("6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P")
PUMP_CREATE_PREFIX = struct.pack("<Q", 8576854823835016728)  # legacy "create"
PUMP_CREATE_V2_PREFIX = bytes([214, 144, 76, 236, 95, 139, 49, 180])  # "create_v2"

# Position of the "user" account differs between the two instructions
USER_ACCOUNT_INDEX = {PUMP_CREATE_PREFIX: 7, PUMP_CREATE_V2_PREFIX: 5}


def create_geyser_channel() -> grpc.aio.Channel:
    """Establish a secure connection to the Geyser endpoint."""
    if AUTH_TYPE == "x-token":
        auth = grpc.metadata_call_credentials(
            lambda _, callback: callback((("x-token", GEYSER_API_TOKEN),), None)
        )
    else:  # Basic authentication
        auth = grpc.metadata_call_credentials(
            lambda _, callback: callback(
                (("authorization", f"Basic {GEYSER_API_TOKEN}"),), None
            )
        )

    creds = grpc.composite_channel_credentials(grpc.ssl_channel_credentials(), auth)
    # Keepalive pings stop idle connections from being closed
    options = [
        ("grpc.keepalive_time_ms", 30000),
        ("grpc.keepalive_timeout_ms", 10000),
        ("grpc.keepalive_permit_without_calls", True),
        ("grpc.http2.min_time_between_pings_ms", 10000),
        # Updates can exceed the 4 MB gRPC default
        ("grpc.max_receive_message_length", 64 * 1024 * 1024),
    ]

    return grpc.aio.secure_channel(GEYSER_ENDPOINT, creds, options=options)


def create_subscription_request():
    """Create a subscription request for Pump.fun transactions."""
    request = geyser_pb2.SubscribeRequest()
    request.transactions["pump_filter"].account_include.append(str(PUMP_PROGRAM_ID))
    request.transactions["pump_filter"].failed = False
    request.commitment = geyser_pb2.CommitmentLevel.PROCESSED
    return request


def get_all_account_keys(tx_info) -> list[bytes]:
    """Return every account key of a transaction, in the order instructions index them.

    Versioned (v0) transactions can load extra accounts from address lookup tables.
    Those keys are not in the message: they come in the transaction metadata, and are
    indexed after the message keys, writable ones first.
    """
    return [
        *tx_info.transaction.message.account_keys,
        *tx_info.meta.loaded_writable_addresses,
        *tx_info.meta.loaded_readonly_addresses,
    ]


def get_all_instructions(tx_info) -> list:
    """Return top-level and inner instructions.

    Inner instructions matter because launch tools often create the token from
    their own program, which calls pump.fun.
    """
    instructions = list(tx_info.transaction.message.instructions)
    for inner in tx_info.meta.inner_instructions:
        instructions.extend(inner.instructions)
    return instructions


def decode_create_instruction(ix_data: bytes, keys, accounts) -> dict:
    """Decode a create or create_v2 instruction from transaction data."""
    offset = 8  # Skip the 8-byte discriminator

    def get_account_key(index):
        """Extract account public key by index."""
        if index >= len(accounts):
            return "N/A"
        account_index = accounts[index]
        return base58.b58encode(keys[account_index]).decode()

    def read_string():
        """Read length-prefixed string from instruction data."""
        nonlocal offset
        length = struct.unpack_from("<I", ix_data, offset)[0]  # Read 4-byte length
        offset += 4
        value = ix_data[offset : offset + length].decode()  # Read string data
        offset += length
        return value

    def read_pubkey():
        """Read 32-byte public key from instruction data."""
        nonlocal offset
        value = base58.b58encode(ix_data[offset : offset + 32]).decode()
        offset += 32
        return value

    # Both instructions start with the same four arguments
    name = read_string()
    symbol = read_string()
    uri = read_string()
    creator = read_pubkey()

    return {
        "name": name,
        "symbol": symbol,
        "uri": uri,
        "creator": creator,
        "mint": get_account_key(0),  # New token mint address
        "bonding_curve": get_account_key(2),  # Price discovery mechanism
        "associated_bonding_curve": get_account_key(3),  # Token account for curve
        "user": get_account_key(
            USER_ACCOUNT_INDEX[bytes(ix_data[:8])]
        ),  # Transaction signer
    }


def print_token_info(info, signature):
    """Print formatted token information."""
    print("\n🎯 New Pump.fun token detected!")
    print(f"Name: {info['name']} | Symbol: {info['symbol']}")
    print(f"Mint: {info['mint']}")
    print(f"Bonding curve: {info['bonding_curve']}")
    print(f"Associated bonding curve: {info['associated_bonding_curve']}")
    print(f"Creator: {info['creator']}")
    print(f"User: {info['user']}")
    print(f"Signature: {signature}")


def process_transaction(tx_info) -> None:
    """Print every token created in a transaction."""
    keys = get_all_account_keys(tx_info)

    for ix in get_all_instructions(tx_info):
        # Quick check: is this a pump.fun create instruction?
        if ix.data[:8] not in USER_ACCOUNT_INDEX:
            continue
        if keys[ix.program_id_index] != bytes(PUMP_PROGRAM_ID):
            continue

        try:
            info = decode_create_instruction(ix.data, keys, ix.accounts)
        except (IndexError, struct.error, UnicodeDecodeError) as e:
            print(f"⚠️ Error decoding instruction: {e}")
            continue
        print_token_info(info, base58.b58encode(tx_info.signature).decode())


async def monitor_pump():
    """Monitor Solana blockchain for new Pump.fun token creations."""
    print(f"Starting Pump.fun token monitor using {AUTH_TYPE.upper()} authentication")

    while True:
        try:
            print("📡 Connecting to Yellowstone gRPC...")
            async with create_geyser_channel() as channel:
                stub = geyser_pb2_grpc.GeyserStub(channel)
                request = create_subscription_request()
                print("🔍 Monitoring for new Pump.fun token launches...")
                print("-" * 50)

                async for update in stub.Subscribe(iter([request])):
                    # Only process transaction updates (the server also sends pings)
                    if update.HasField("transaction"):
                        process_transaction(update.transaction.transaction)

            print("\n❌ Stream closed by the server. Reconnecting in 3 seconds...")
        except grpc.RpcError as e:
            print(f"\n❌ Connection lost ({e.code().name}: {e.details()}).")
            if e.code() == grpc.StatusCode.UNAUTHENTICATED:
                print(
                    "   Check GEYSER_ENDPOINT and GEYSER_API_TOKEN in your .env file."
                )
            print("   Reconnecting in 3 seconds...")
        await asyncio.sleep(3)


if __name__ == "__main__":
    try:
        asyncio.run(monitor_pump())
    except KeyboardInterrupt:
        print("\n🛑 Monitor stopped by user")
    except Exception as e:
        print(f"❌ Fatal error: {e}")
