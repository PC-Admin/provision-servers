#!/usr/bin/env python3
"""Build the custom cloud images that spawn.yml creates Proxmox VMs from.

Downloads each pinned official cloud image into ./images/, verifies it, then saves a
compressed copy with qemu-guest-agent installed as ./images/<download>-custom.qcow2.
The download itself is never modified. Steps that are already done are skipped.

Also pins the Proxmox LXC templates for containers. Those aren't built here, each
Proxmox node downloads them itself (upload-images.yml).

Usage:
  ./image-creator.py              build every image
  ./image-creator.py debian-13    build only the images named
  ./image-creator.py --list       print {key: custom filename} as JSON (used by spawn.yml and upload-images.yml)
  ./image-creator.py --list-lxc   print {key: LXC template filename} as JSON (used by spawn.yml and upload-images.yml)
"""

import argparse
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

# Pinned upstream builds. To update one, change its url and build_id, then re-run the script.
IMAGES = {
    "debian-13": {
        "url": "https://cloud.debian.org/images/cloud/trixie/20261026-2643/debian-13-genericcloud-amd64-20261026-2643.tar.xz",
        "checksums": "SHA512SUMS",
        "algorithm": "sha512",
        "build_id": "20261026-2643",
    },
    "ubuntu-26.04": {
        "url": "https://cloud-images.ubuntu.com/minimal/releases/resolute/release-20261024/ubuntu-26.04-minimal-cloudimg-amd64.img",
        "checksums": "SHA256SUMS",
        "algorithm": "sha256",
        "build_id": "20261024",
        "signature": "SHA256SUMS.gpg",
        "keyring": "/usr/share/keyrings/ubuntu-cloudimage-keyring.gpg",
    },
}

# Pinned Proxmox LXC templates, with the same keys as IMAGES. Each node downloads them from the
# Proxmox appliance index, which checks them against its signed checksums. To update one, change
# it to the newer filename listed by `pveam available --section system` or the node's Templates button.
LXC_TEMPLATES = {
    "debian-13": "debian-13-standard_13.6-1_amd64.tar.zst",
    "ubuntu-26.04": "ubuntu-26.04-standard_26.04-1_amd64.tar.zst",
}

IMAGES_DIR = Path(__file__).resolve().parent / "images"
TOOLS = ["virt-customize", "virt-cat", "virt-ls", "virt-sparsify", "qemu-img", "tar", "xz", "gpgv"]
APT_INSTALL = "sudo apt install libguestfs-tools qemu-utils xz-utils gpgv ubuntu-cloudimage-keyring"


def split_name(filename):
    """Split an upstream filename into (stem, extension), e.g. ('debian-13-...-2643', '.tar.xz')."""
    for ext in (".tar.xz", ".img"):
        if filename.endswith(ext):
            return filename[: -len(ext)], ext
    sys.exit(f"Don't know how to handle {filename}, expected a .tar.xz or .img file")


def download_name(image):
    """The upstream filename, with the build ID added if it's missing (Ubuntu's)."""
    stem, ext = split_name(image["url"].rsplit("/", 1)[1])
    if image["build_id"] not in stem:
        stem = f"{stem}-{image['build_id']}"
    return stem + ext


def custom_name(image):
    return split_name(download_name(image))[0] + "-custom.qcow2"


def check_prerequisites(keys):
    missing = [tool for tool in TOOLS if not shutil.which(tool)]
    missing += [IMAGES[k]["keyring"] for k in keys if "keyring" in IMAGES[k] and not os.path.exists(IMAGES[k]["keyring"])]
    if missing:
        sys.exit(f"Missing: {', '.join(missing)}\nInstall them with:\n  {APT_INSTALL}")

    unreadable = [k for k in glob.glob("/boot/vmlinuz-*") if not os.access(k, os.R_OK)]
    if unreadable:
        sys.exit(
            f"libguestfs needs to read the host kernel, but {', '.join(unreadable)} is only readable by root.\n"
            "Fix it with:\n  sudo chmod 0644 /boot/vmlinuz-*\n"
            "Ubuntu resets this on kernel updates, so you may need to run it again later."
        )

    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        print(
            "Warning: /dev/kvm isn't accessible, so libguestfs will be much slower.\n"
            "Fix it with:  sudo usermod -aG kvm $USER  (then log out and back in)",
            file=sys.stderr,
        )


def run(*cmd):
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def read(*cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def fetch(url):
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def verify_signature(data, signature, keyring):
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "data").write_bytes(data)
        Path(tmp, "data.gpg").write_bytes(signature)
        result = subprocess.run(
            ["gpgv", "--keyring", keyring, f"{tmp}/data.gpg", f"{tmp}/data"], capture_output=True, text=True
        )
    if result.returncode != 0:
        sys.exit(f"The checksum file's GPG signature is invalid:\n{result.stderr}")


def download(image):
    dest = IMAGES_DIR / download_name(image)
    if dest.exists():
        print(f"Already downloaded: {dest.name}")
        return dest

    base_url, upstream_name = image["url"].rsplit("/", 1)
    checksums = fetch(f"{base_url}/{image['checksums']}")
    if "signature" in image:
        verify_signature(checksums, fetch(f"{base_url}/{image['signature']}"), image["keyring"])
    expected = None
    for line in checksums.decode().splitlines():
        digest, _, name = line.partition(" ")
        if name.strip().lstrip("*") == upstream_name:
            expected = digest
    if not expected:
        sys.exit(f"{upstream_name} isn't listed in {base_url}/{image['checksums']}")

    print(f"Downloading {image['url']}", flush=True)
    part = dest.with_name(dest.name + ".part")
    digest = hashlib.new(image["algorithm"])
    with urllib.request.urlopen(image["url"], timeout=60) as response, open(part, "wb") as f:
        while chunk := response.read(1024 * 1024):
            digest.update(chunk)
            f.write(chunk)
    if digest.hexdigest() != expected:
        part.unlink()
        sys.exit(f"Checksum mismatch for {upstream_name}: expected {expected}, got {digest.hexdigest()}")
    part.rename(dest)
    print(f"Verified {image['algorithm']} checksum of {dest.name}")
    return dest


def verify_clean(disk):
    """Fail unless the customised image has no machine-id, SSH host keys or apt cache."""
    problems = []
    if read("virt-cat", "-a", disk, "/etc/machine-id").strip():
        problems.append("/etc/machine-id isn't empty")
    if [f for f in read("virt-ls", "-a", disk, "/etc/ssh").split() if f.startswith("ssh_host_")]:
        problems.append("/etc/ssh has host keys")
    if [f for f in read("virt-ls", "-a", disk, "/var/lib/apt/lists").split() if f not in ("lock", "partial")]:
        problems.append("/var/lib/apt/lists isn't empty")
    if [f for f in read("virt-ls", "-a", disk, "/var/cache/apt/archives").split() if f.endswith(".deb")]:
        problems.append("/var/cache/apt/archives has packages")
    if problems:
        sys.exit(f"The customised image isn't clean: {'; '.join(problems)}")


def build(key, image):
    dest = IMAGES_DIR / custom_name(image)
    if dest.exists():
        print(f"Already built: {dest.name}")
        return

    source = download(image)
    with tempfile.TemporaryDirectory(prefix=f".{key}-", dir=IMAGES_DIR) as work:
        disk = f"{work}/work.qcow2"
        if source.name.endswith(".tar.xz"):
            run("tar", "-xJf", str(source), "-C", work, "disk.raw")
            run("qemu-img", "convert", "-f", "raw", "-O", "qcow2", f"{work}/disk.raw", disk)
            os.unlink(f"{work}/disk.raw")
        else:
            run("qemu-img", "convert", "-f", "qcow2", "-O", "qcow2", str(source), disk)

        run(
            "virt-customize", "-a", disk,
            "--install", "qemu-guest-agent",
            "--run-command", "apt-get clean && rm -rf /var/lib/apt/lists/* && rm -f /etc/ssh/ssh_host_*",
            "--truncate", "/etc/machine-id",
        )
        verify_clean(disk)
        # Zeroes the blocks freed by apt, which makes the compressed image about a quarter smaller
        run("virt-sparsify", "--in-place", disk)

        part = dest.with_name(dest.name + ".part")
        run("qemu-img", "convert", "-c", "-f", "qcow2", "-O", "qcow2", disk, str(part))
        part.rename(dest)
    print(f"Built {dest.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("keys", nargs="*", metavar="KEY", help=f"images to build: {', '.join(IMAGES)} (default: all)")
    parser.add_argument("--list", action="store_true", help="print {key: custom filename} as JSON and exit")
    parser.add_argument("--list-lxc", action="store_true", help="print {key: LXC template filename} as JSON and exit")
    args = parser.parse_args()

    if args.list:
        print(json.dumps({key: custom_name(image) for key, image in IMAGES.items()}))
        return

    if args.list_lxc:
        print(json.dumps(LXC_TEMPLATES))
        return

    unknown = [key for key in args.keys if key not in IMAGES]
    if unknown:
        parser.error(f"unknown image {', '.join(unknown)}, choose from {', '.join(IMAGES)}")

    keys = args.keys or list(IMAGES)
    # Only checked when something needs building, so a re-run doesn't fail on a missing prerequisite
    to_build = [key for key in keys if not (IMAGES_DIR / custom_name(IMAGES[key])).exists()]
    if to_build:
        check_prerequisites(to_build)
    IMAGES_DIR.mkdir(exist_ok=True)
    for key in keys:
        build(key, IMAGES[key])


if __name__ == "__main__":
    main()
