#!/usr/bin/env python3
"""Write a GPT partition table into a disk image file.

Three partitions, fixed for FlariumOS:

  1  BIOS boot     1 MiB    GRUB core.img, loaded by a BIOS machine
  2  EFI system   64 MiB    FAT32, /EFI/BOOT/BOOTX64.EFI, loaded by UEFI
  3  Flarium      rest     ext4, the root filesystem

No root and no loop device are needed: the table is written straight into the
file, the same way sfdisk or parted would write it to a disk. The GUIDs come
from fixed names, so two builds of the same tree produce the same PARTUUIDs and
the same image byte for byte.

Prints KEY=VALUE lines on stdout so the build script can read the layout.
"""
from __future__ import annotations

import argparse
import os
import struct
import sys
import uuid
import zlib

SECTOR = 512
BIOS_LBA = 2048
BIOS_SECTORS = 2048                      # 1 MiB
ESP_LBA = BIOS_LBA + BIOS_SECTORS        # 4096
ESP_SECTORS = 131072                     # 64 MiB
ROOT_LBA = ESP_LBA + ESP_SECTORS         # 135168
TAIL_SECTORS = 2048                      # room for the backup header + entries

ENTRIES = 128
ENTRY_SIZE = 128
NAMESPACE = uuid.UUID("6f1c1a52-8a1e-5f43-9a02-6f6c61726975")  # "flarium"

TYPE_BIOS = uuid.UUID("21686148-6449-6E6F-744E-656564454649")
TYPE_ESP = uuid.UUID("C12A7328-F81F-11D2-BA4B-00A0C93EC93B")
TYPE_LINUX = uuid.UUID("0FC63DAF-8483-4772-8E79-3D69D8477DE4")


def fixed(name: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, "flarium-" + name)


def partition_entry(type_guid: uuid.UUID, unique: uuid.UUID,
                    first: int, last: int, name: str) -> bytes:
    return (type_guid.bytes_le + unique.bytes_le
            + struct.pack("<QQQ", first, last, 0)
            + name.encode("utf-16-le").ljust(72, b"\x00"))


def header(my_lba: int, alt_lba: int, first_usable: int, last_usable: int,
           disk_guid: uuid.UUID, entries_lba: int, entries_crc: int) -> bytes:
    body = (b"EFI PART"
            + struct.pack("<IIII", 0x00010000, 92, 0, 0)
            + struct.pack("<QQQQ", my_lba, alt_lba, first_usable, last_usable)
            + disk_guid.bytes_le
            + struct.pack("<QIII", entries_lba, ENTRIES, ENTRY_SIZE, entries_crc))
    crc = zlib.crc32(body) & 0xFFFFFFFF
    return body[:16] + struct.pack("<I", crc) + body[20:]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--root-bytes", type=int, required=True,
                    help="bytes the root filesystem needs; rounded up to a MiB")
    args = ap.parse_args()

    root_sectors = (args.root_bytes + SECTOR - 1) // SECTOR
    root_sectors = (root_sectors + 2047) // 2048 * 2048      # 1 MiB alignment
    image_sectors = ROOT_LBA + root_sectors + TAIL_SECTORS

    bios = partition_entry(TYPE_BIOS, fixed("bios-boot"),
                           BIOS_LBA, BIOS_LBA + BIOS_SECTORS - 1, "BIOS boot")
    esp = partition_entry(TYPE_ESP, fixed("efi-system"),
                          ESP_LBA, ESP_LBA + ESP_SECTORS - 1, "EFI system")
    root_part = fixed("root")
    root = partition_entry(TYPE_LINUX, root_part,
                           ROOT_LBA, ROOT_LBA + root_sectors - 1, "flarium")

    entries = (bios + esp + root).ljust(ENTRIES * ENTRY_SIZE, b"\x00")
    entries_crc = zlib.crc32(entries) & 0xFFFFFFFF

    # Protective MBR: one 0xEE entry that covers the whole disk. Firmware and
    # older tools look at this sector first.
    mbr = bytearray(SECTOR)
    mbr[446] = 0x00
    mbr[447:450] = bytes((0x00, 0x02, 0x00))          # start CHS: not used for >8 GiB
    mbr[450] = 0xEE
    mbr[451:454] = bytes((0xFF, 0xFF, 0xFF))          # end CHS
    struct.pack_into("<II", mbr, 454, 1, min(image_sectors - 1, 0xFFFFFFFF))
    mbr[510:512] = b"\x55\xAA"

    with open(args.image, "wb") as f:
        f.truncate(image_sectors * SECTOR)

    with open(args.image, "r+b") as f:
        f.write(mbr)
        f.seek(SECTOR)
        f.write(header(1, image_sectors - 1, 34, ROOT_LBA + root_sectors,
                       fixed("disk"), 2, entries_crc))
        f.seek(2 * SECTOR)
        f.write(entries)
        backup_entries_lba = image_sectors - 33
        f.seek(backup_entries_lba * SECTOR)
        f.write(entries)
        f.seek((image_sectors - 1) * SECTOR)
        f.write(header(image_sectors - 1, 1, 34, ROOT_LBA + root_sectors,
                       fixed("disk"), backup_entries_lba, entries_crc))

    partuuid = uuid.UUID(bytes_le=root_part.bytes_le)
    print(f"image_bytes={os.path.getsize(args.image)}")
    print(f"image_sectors={image_sectors}")
    print(f"bios_lba={BIOS_LBA}")
    print(f"bios_bytes={BIOS_SECTORS * SECTOR}")
    print(f"esp_lba={ESP_LBA}")
    print(f"esp_bytes={ESP_SECTORS * SECTOR}")
    print(f"root_lba={ROOT_LBA}")
    print(f"root_bytes={root_sectors * SECTOR}")
    print(f"root_partuuid={partuuid}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
