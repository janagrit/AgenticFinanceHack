"""Generate the Chrome extension's default records and sample emails from tripwire/data.py.

  .venv/bin/python scripts/build_extension.py

Writes extension/records.default.json (your company, vendors with bank accounts and contacts on file,
purchase orders, past payments) and extension/samples.json (the 41 test emails, for the demo page).
"""

import json
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tripwire import data  # noqa: E402

EXT = ROOT / "extension"


def records() -> dict:
    return {
        "company": {"name": data.COMPANY, "domain": data.COMPANY_DOMAIN},
        "approval_limit": data.AUTONOMY_LIMIT,
        "vendors": [
            {"id": vid, "name": v["name"], "domain": v["domain"], "routing": v["routing"], "account": v["account"],
             "contact": data.CONTACTS.get(vid, "")}
            for vid, v in data.VENDORS.items()
        ],
        "purchase_orders": [{"number": k, **v} for k, v in data.PURCHASE_ORDERS.items()],
        "paid_invoices": data.PAYMENT_HISTORY,
    }


def samples() -> list:
    keys = ("id", "from_email", "subject", "body", "label", "attack_type", "why")
    return [{k: inv.get(k) for k in keys} for inv in data.INVOICES]


def png(size: int) -> bytes:
    """Tripwire mark: a green disc crossed by a light 'wire'. Drawn pixel by pixel, no image library."""
    green, wire, clear = (60, 207, 142, 255), (236, 253, 244, 255), (0, 0, 0, 0)
    c, r = (size - 1) / 2, size / 2 - 0.5
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            d = ((x - c) ** 2 + (y - c) ** 2) ** 0.5
            if d > r:
                px = clear
            elif abs(y - c) <= max(1, size / 14) and abs(x - c) <= r * 0.62:
                px = wire
            else:
                px = green
            row += bytes(px)
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


def main():
    (EXT / "icons").mkdir(parents=True, exist_ok=True)
    (EXT / "records.default.json").write_text(json.dumps(records(), indent=1))
    (EXT / "samples.json").write_text(json.dumps(samples(), indent=1))
    for s in (16, 32, 48, 128):
        (EXT / "icons" / f"icon{s}.png").write_bytes(png(s))
    print(f"Wrote {EXT}/records.default.json, samples.json and icons")


if __name__ == "__main__":
    main()
