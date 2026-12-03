#!/usr/bin/env python3
"""Build the custom images that upload-images.yml uploads to Proxmox.

Downloads each pinned official image into ./images/ and verifies it. The download itself is never
modified. Steps that are already done are skipped.

- Cloud images: saves a compressed copy with qemu-guest-agent installed as ./images/<download>-custom.qcow2.
- ISO installers (Proxmox Backup Server): saves a copy that installs itself without any input, using
  Proxmox's auto-installer, as ./images/<download>-auto.iso. It needs --ssh-key, the public key that
  can log in as root on every VM installed from it.

Usage:
  ./image-creator.py --ssh-key ~/.ssh/key.pub          build every image
  ./image-creator.py debian-13                         build only the images named
  ./image-creator.py pbs-4 --ssh-key ~/.ssh/key.pub    build the PBS ISO (requires SSH key)
  ./image-creator.py --list                            print {key: custom filename} as JSON (used by spawn.yml and upload-images.yml)
"""

import argparse
import glob
import hashlib
import json
import os
import secrets
import shutil
import string
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

# Pinned upstream builds. To update one, change its url and build_id, then re-run the script.
# "kind" is "cloud" unless set.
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
    "pbs-4": {
        "kind": "iso",
        "url": "https://enterprise.proxmox.com/iso/proxmox-backup-server_4.2-1.iso",
        "checksums": "SHA256SUMS",
        "algorithm": "sha256",
        "build_id": "4.2-1",
        "signature": "SHA256SUMS.asc",
        # SHA256SUMS is signed with both keys, and gpgv fails unless it can check every signature
        "pinned_keyrings": ["proxmox-release-trixie", "proxmox-release-bookworm"],
        "answer_file": "image-files/pbs-answer.toml",
        "first_boot": "image-files/pbs-first-boot.sh",
    },
}

# Other files the ISO builds download into images/, each pinned to a checksum.
# - The release keys' sha512 sums are the ones Proxmox publishes in its install docs, and their
#   fingerprints match the ones listed on https://enterprise.proxmox.com/iso/
# - The .deb's sha256 is from the trixie pbs-no-subscription Packages index. That index's own sha256
#   matches the suite's Release file, whose signature was checked with gpgv against the trixie key.
#   To update it, repeat that check and copy the new Filename and SHA256 from the index.
PINNED = {
    "proxmox-release-trixie": {
        "url": "https://enterprise.proxmox.com/debian/proxmox-release-trixie.gpg",
        "algorithm": "sha512",
        "digest": "8678f2327c49276615288d7ca11e7d296bc8a2b96946fe565a9c81e533f9b15a5dbbad210a0ad5cd46d361ff1d3c4bac55844bc296beefa4f88b86e44e69fa51",
    },
    "proxmox-release-bookworm": {
        "url": "https://enterprise.proxmox.com/debian/proxmox-release-bookworm.gpg",
        "algorithm": "sha512",
        "digest": "7da6fe34168adc6e479327ba517796d4702fa2f8b4f0a9833f5ea6e6b48f6507a6da403a274fe201595edc86a84463d50383d07f64bdde2e3658108db7d6dc87",
    },
    "proxmox-auto-install-assistant": {
        "url": "http://download.proxmox.com/debian/pbs/dists/trixie/pbs-no-subscription/binary-amd64/proxmox-auto-install-assistant_9.2.14_amd64.deb",
        "algorithm": "sha256",
        "digest": "a91754a17d10b41d07ff6bcc067fd4a3122f91bf8dcea3e74161eba73b638488",
    },
}

REPO_DIR = Path(__file__).resolve().parent
IMAGES_DIR = REPO_DIR / "images"
TOOLS = {
    "cloud": ["virt-customize", "virt-cat", "virt-ls", "virt-sparsify", "qemu-img", "tar", "xz", "gpgv"],
    "iso": ["xorriso", "dpkg-deb", "openssl", "gpgv"],
}
APT_PACKAGES = {
    "cloud": ["libguestfs-tools", "qemu-utils", "xz-utils", "gpgv", "ubuntu-cloudimage-keyring"],
    "iso": ["xorriso", "openssl", "gpgv"],
}


def kind(image):
    return image.get("kind", "cloud")


def split_name(filename):
    """Split an upstream filename into (stem, extension), e.g. ('debian-13-...-2643', '.tar.xz')."""
    for ext in (".tar.xz", ".img", ".iso"):
        if filename.endswith(ext):
            return filename[: -len(ext)], ext
    sys.exit(f"Don't know how to handle {filename}, expected a .tar.xz, .img or .iso file")


def download_name(image):
    """The upstream filename, with the build ID added if it's missing (Ubuntu's)."""
    stem, ext = split_name(image["url"].rsplit("/", 1)[1])
    if image["build_id"] not in stem:
        stem = f"{stem}-{image['build_id']}"
    return stem + ext


def custom_name(image):
    """The built image's filename. spawn.yml and upload-images.yml tell an ISO by its .iso suffix."""
    stem = split_name(download_name(image))[0]
    return stem + ("-auto.iso" if kind(image) == "iso" else "-custom.qcow2")


def check_prerequisites(keys):
    kinds = sorted({kind(IMAGES[k]) for k in keys})
    missing = [tool for k in kinds for tool in TOOLS[k] if not shutil.which(tool)]
    missing += [IMAGES[k]["keyring"] for k in keys if "keyring" in IMAGES[k] and not os.path.exists(IMAGES[k]["keyring"])]
    if missing:
        packages = " ".join(dict.fromkeys(p for k in kinds for p in APT_PACKAGES[k]))
        sys.exit(f"Missing: {', '.join(dict.fromkeys(missing))}\nInstall them with:\n  sudo apt install {packages}")

    if "cloud" not in kinds:
        return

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


def verify_signature(data, signature, keyrings):
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "data").write_bytes(data)
        Path(tmp, "data.gpg").write_bytes(signature)
        keyring_args = [arg for keyring in keyrings for arg in ("--keyring", str(keyring))]
        result = subprocess.run(
            ["gpgv", *keyring_args, f"{tmp}/data.gpg", f"{tmp}/data"], capture_output=True, text=True
        )
    if result.returncode != 0:
        sys.exit(f"The checksum file's GPG signature is invalid:\n{result.stderr}")


def fetch_verified(url, dest, algorithm, expected):
    """Download url to dest, failing unless its checksum is the expected one."""
    print(f"Downloading {url}", flush=True)
    part = dest.with_name(dest.name + ".part")
    digest = hashlib.new(algorithm)
    with urllib.request.urlopen(url, timeout=60) as response, open(part, "wb") as f:
        while chunk := response.read(1024 * 1024):
            digest.update(chunk)
            f.write(chunk)
    if digest.hexdigest() != expected:
        part.unlink()
        sys.exit(f"Checksum mismatch for {url.rsplit('/', 1)[1]}: expected {expected}, got {digest.hexdigest()}")
    part.rename(dest)
    print(f"Verified {algorithm} checksum of {dest.name}")


def download_pinned(name):
    """Download one of the PINNED files into images/, unless it's already there."""
    pinned = PINNED[name]
    dest = IMAGES_DIR / pinned["url"].rsplit("/", 1)[1]
    if not dest.exists():
        fetch_verified(pinned["url"], dest, pinned["algorithm"], pinned["digest"])
    return dest


def download(image):
    dest = IMAGES_DIR / download_name(image)
    if dest.exists():
        print(f"Already downloaded: {dest.name}")
        return dest

    base_url, upstream_name = image["url"].rsplit("/", 1)
    checksums = fetch(f"{base_url}/{image['checksums']}")
    if "signature" in image:
        # A system keyring (Ubuntu's), or pinned keys downloaded into images/ (Proxmox's)
        keyrings = [image["keyring"]] if "keyring" in image else [download_pinned(k) for k in image["pinned_keyrings"]]
        verify_signature(checksums, fetch(f"{base_url}/{image['signature']}"), keyrings)
    expected = None
    for line in checksums.decode().splitlines():
        digest, _, name = line.partition(" ")
        if name.strip().lstrip("*") == upstream_name:
            expected = digest
    if not expected:
        sys.exit(f"{upstream_name} isn't listed in {base_url}/{image['checksums']}")

    fetch_verified(image["url"], dest, image["algorithm"], expected)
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


def build(key, image, ssh_key):
    dest = IMAGES_DIR / custom_name(image)
    if dest.exists():
        print(f"Already built: {dest.name}")
        return

    if kind(image) == "iso":
        build_iso(key, image, ssh_key)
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


def read_ssh_keys(path):
    """The public keys in an authorized_keys style file, one per line."""
    keys = [line.strip() for line in Path(path).expanduser().read_text().splitlines()]
    keys = [k for k in keys if k and not k.startswith("#")]
    if not keys or any(k.startswith("-----") or " " not in k for k in keys):
        sys.exit(f"{path} doesn't look like an SSH public key (.pub) file")
    return keys


def hash_random_password():
    """A SHA-512 crypt hash of a random password that's never written down.

    The auto-installer needs a root password. Nobody knows this one, so root can only log in with the
    SSH key until a human sets a real password with passwd.
    """
    password = secrets.token_urlsafe(32)
    result = subprocess.run(
        ["openssl", "passwd", "-6", "-stdin"], input=password + "\n", check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def build_iso(key, image, ssh_key):
    """Bake an answer file and a first-boot script into the installer ISO, with proxmox-auto-install-assistant."""
    dest = IMAGES_DIR / custom_name(image)
    source = download(image)
    deb = download_pinned("proxmox-auto-install-assistant")

    with tempfile.TemporaryDirectory(prefix=f".{key}-", dir=IMAGES_DIR) as work:
        run("dpkg-deb", "-x", str(deb), f"{work}/assistant")
        assistant = f"{work}/assistant/usr/bin/proxmox-auto-install-assistant"

        # The values are JSON strings, which are also valid TOML strings
        answer = Path(work, "answer.toml")
        template = string.Template((REPO_DIR / image["answer_file"]).read_text())
        answer.write_text(
            template.substitute(
                root_ssh_keys=", ".join(json.dumps(k) for k in read_ssh_keys(ssh_key)),
                root_password_hashed=json.dumps(hash_random_password()),
            )
        )
        run(assistant, "validate-answer", str(answer))

        part = dest.with_name(dest.name + ".part")
        part.unlink(missing_ok=True)
        run(
            assistant, "prepare-iso", str(source),
            "--fetch-from", "iso",
            "--answer-file", str(answer),
            "--on-first-boot", str(REPO_DIR / image["first_boot"]),
            "--tmp", work,
            "--output", str(part),
        )
        part.rename(dest)
    print(f"Built {dest.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("keys", nargs="*", metavar="KEY", help=f"images to build: {', '.join(IMAGES)} (default: all)")
    parser.add_argument("--list", action="store_true", help="print {key: custom filename} as JSON and exit")
    parser.add_argument(
        "--ssh-key", metavar="PUBKEY",
        help="public key file that can log in as root on VMs installed from an ISO, needed to build an ISO",
    )
    args = parser.parse_args()

    if args.list:
        print(json.dumps({key: custom_name(image) for key, image in IMAGES.items()}))
        return

    unknown = [key for key in args.keys if key not in IMAGES]
    if unknown:
        parser.error(f"unknown image {', '.join(unknown)}, choose from {', '.join(IMAGES)}")

    keys = args.keys or list(IMAGES)
    # Only checked when something needs building, so a re-run doesn't fail on a missing prerequisite
    to_build = [key for key in keys if not (IMAGES_DIR / custom_name(IMAGES[key])).exists()]
    isos = [key for key in to_build if kind(IMAGES[key]) == "iso"]
    if isos and not args.ssh_key:
        others = [key for key in keys if key not in isos]
        parser.error(
            f"building {', '.join(isos)} needs --ssh-key, e.g. --ssh-key ~/.ssh/id_ed25519.pub"
            + (f", or name only the other images: {' '.join(others)}" if others else "")
        )
    if to_build:
        check_prerequisites(to_build)
    IMAGES_DIR.mkdir(exist_ok=True)
    for key in keys:
        build(key, IMAGES[key], args.ssh_key)


if __name__ == "__main__":
    main()
