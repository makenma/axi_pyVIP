"""Deterministic, serial replay shared by the two AXI masters."""

PATTERN = 0xFEDCBA98765432100123456789ABCDEF


def cases(mode):
    ace = mode == "ace"
    address = 0x2000 if ace else 0x1000
    return [
        dict(write=True, id=3, address=address, data=PATTERN, strobe=0xFFFF,
             domain=3 if ace else 0, trace=int(ace), user=5 if ace else 0),
        dict(write=False, id=7, address=address, data=PATTERN, strobe=0,
             domain=3 if ace else 0, trace=int(ace), user=10 if ace else 0),
    ]


def write_vendor_replay(path, records):
    path.write_text("".join(
        f"{int(row['write'])} {row['id']:x} {row['address']:x} {row['data']:x} "
        f"{row['strobe']:x} {row['domain']} {row['trace']} {row['user']:x}\n"
        for row in records
    ))
