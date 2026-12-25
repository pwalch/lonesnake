#!/usr/bin/env python

from argparse import ArgumentParser
from dataclasses import dataclass
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from textwrap import dedent

import requests
from bs4 import BeautifulSoup

PYTHON_DOWNLOADS_URL = "https://www.python.org/downloads/"
PYTHON_FTP_URL = "https://www.python.org/ftp/python"
DOWNLOAD_ATTEMPTS = 3
DOWNLOAD_TIMEOUT_SECONDS = 60
README_PATH = "README.md"
LONESNAKE_SCRIPT_PATH = "lonesnake"
LONESNAKE_KIT_SCRIPT_PATH = os.path.join("helpers", "lonesnake-kit")
SHA256SUMS_PATH = "SHA256SUMS"

SHA256_TABLE_BEGIN_MARKER = "# CPYTHON_SHA256_TABLE_BEGIN"
SHA256_TABLE_END_MARKER = "# CPYTHON_SHA256_TABLE_END"

# Sigstore identities of the CPython release managers. A source tarball is only
# added to the checksum table when its Sigstore bundle was signed by one of
# them, so that a tampered tarball served with its own bundle is rejected.
# When a new release manager signs a release, CI fails and this set has to be
# extended after checking who they are on 'python.org'.
ACCEPTED_SIGNER_IDENTITIES = frozenset(
    {
        ("nad@python.org", "https://accounts.google.com"),
        ("lukasz@python.org", "https://accounts.google.com"),
        ("pablogsal@python.org", "https://accounts.google.com"),
        ("thomas@python.org", "https://accounts.google.com"),
        ("hugo@python.org", "https://github.com/login/oauth"),
    }
)

# Fulcio certificate extensions holding the OIDC issuer of the signer. The
# certificates of CPython 3.11.0 to 3.11.2 only have the legacy one.
FULCIO_ISSUER_OID = "1.3.6.1.4.1.57264.1.8"
FULCIO_LEGACY_ISSUER_OID = "1.3.6.1.4.1.57264.1.1"

# CPython releases published before Sigstore was adopted have no bundle, so
# their checksum can only be recorded as served by 'python.org' over TLS.
FIRST_SIGSTORE_VERSION = (3, 11, 0)


@dataclass(frozen=True, order=True)
class SemanticVersion:
    major: int
    minor: int
    patch: int

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"

    @property
    def minor_version(self) -> str:
        return f"{self.major}.{self.minor}"


def main() -> None:
    parser = ArgumentParser(description="Manage lonesnake script versions.")
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser(
        "current-prog-version", help="Get the PROG_VERSION from lonesnake script"
    )
    subparsers.add_parser(
        "next-prog-version",
        help=(
            "Get the next PROG_VERSION by adding 1 minor version to existing "
            "PROG_VERSION from lonesnake script"
        ),
    )
    subparsers.add_parser(
        "is-new-update-available",
        help=(
            "Check if new updates are available on python.org compared to "
            "lonesnake script patch block. Only the releases that are in the "
            "checksum table are considered"
        ),
    )
    subparsers.add_parser(
        "overwrite-latest-patch-block",
        help=(
            "Overwrite the latest patch block in lonesnake script, with the "
            "latest releases that are in the checksum table"
        ),
    )
    subparsers.add_parser(
        "overwrite-sha256-table",
        help=(
            "Add the source tarball checksum of every supported CPython "
            "release that is missing from the table of the lonesnake script. "
            "Exits with an error if some of them could not be verified, after "
            "having added all the others"
        ),
    )
    subparsers.add_parser(
        "overwrite-sha256sums",
        help=(
            "Overwrite the SHA256SUMS file with the checksum of the lonesnake "
            "script, so that users can verify the script they download"
        ),
    )
    subparsers.add_parser(
        "check-sha256-table",
        help=(
            "Check that the lonesnake script can install every version it "
            "advertises, in other words that its checksum table covers them"
        ),
    )
    overwrite_prog_version_parser = subparsers.add_parser(
        "overwrite-prog-version",
        help="Overwrite the PROG_VERSION in lonesnake and lonesnake-kit and README",
    )
    overwrite_prog_version_parser.add_argument("prog_version")

    args = parser.parse_args()
    if args.command == "current-prog-version":
        lonesnake_prog_version = find_prog_version(LONESNAKE_SCRIPT_PATH)
        print(lonesnake_prog_version)
    elif args.command == "next-prog-version":
        lonesnake_prog_version = find_prog_version(LONESNAKE_SCRIPT_PATH)
        print(
            SemanticVersion(
                major=lonesnake_prog_version.major,
                minor=lonesnake_prog_version.minor + 1,
                patch=lonesnake_prog_version.patch,
            )
        )
    elif args.command == "is-new-update-available":
        pythondotorg_versions = collect_installable_versions(LONESNAKE_SCRIPT_PATH)
        lonesnake_versions = collect_lonesnake_versions(LONESNAKE_SCRIPT_PATH)
        required_updates = determine_required_cpython_patch_updates(
            pythondotorg_versions, lonesnake_versions
        )

        if len(required_updates) >= 1:
            print(
                "The following CPython version updates can be applied to the "
                "lonesnake script:"
            )
            for update in required_updates:
                print(f"- minor {update[0]}: {update[1].patch} => {update[2].patch}")
        else:
            print("NO UPDATE AVAILABLE")
    elif args.command == "overwrite-latest-patch-block":
        pythondotorg_versions = collect_installable_versions(LONESNAKE_SCRIPT_PATH)
        overwrite_latest_patch_block(LONESNAKE_SCRIPT_PATH, pythondotorg_versions)
    elif args.command == "overwrite-sha256-table":
        overwrite_sha256_table(LONESNAKE_SCRIPT_PATH)
    elif args.command == "overwrite-sha256sums":
        overwrite_sha256sums(SHA256SUMS_PATH, LONESNAKE_SCRIPT_PATH)
    elif args.command == "check-sha256-table":
        check_sha256_table(LONESNAKE_SCRIPT_PATH)
    elif args.command == "overwrite-prog-version":
        new_prog_version = parse_prog_version(args.prog_version)
        overwrite_scripts_prog_version(
            LONESNAKE_SCRIPT_PATH,
            LONESNAKE_KIT_SCRIPT_PATH,
            new_prog_version,
        )
        overwrite_readme_prog_version(README_PATH, new_prog_version)
    else:
        parser.print_help()


def extract_versions(html_content: str) -> list[SemanticVersion]:
    soup = BeautifulSoup(html_content, "html.parser")
    download_list_widget = soup.find("div", class_="row download-list-widget")
    version_container = download_list_widget.find(
        "ol", class_="list-row-container menu"
    )
    version_spans = version_container.find_all("span", class_="release-number")

    return sorted(
        [pythondotorg_version_to_semantic(span.text) for span in version_spans]
    )


def pythondotorg_version_to_semantic(version_string: str) -> SemanticVersion:
    pattern = re.compile(r"Python (\d+)\.(\d+)\.(\d+)")
    version_match = pattern.search(version_string)
    if not version_match:
        raise ValueError(f"Invalid version string format: {version_string}")
    major, minor, patch = map(int, version_match.groups())
    return SemanticVersion(major=major, minor=minor, patch=patch)


def parse_prog_version(version_string) -> SemanticVersion:
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)$", version_string)
    if not match:
        raise RuntimeError(
            f"Invalid version format: {version_string}. Expected format: X.Y.Z"
        )

    return SemanticVersion(
        int(match.group(1)), int(match.group(2)), int(match.group(3))
    )


def get_latest_patch_versions(
    versions: list[SemanticVersion],
) -> dict[str, SemanticVersion]:
    latest_versions: dict[str, SemanticVersion] = {}

    for version in versions:
        if (
            version.minor_version not in latest_versions
            or version.patch > latest_versions[version.minor_version].patch
        ):
            latest_versions[version.minor_version] = version

    return latest_versions


def collect_installable_versions(
    lonesnake_script_path: str,
) -> dict[str, SemanticVersion]:
    # The script refuses to install the releases that are not in its checksum
    # table, so it must not advertise them as the latest patch.
    checksums = read_sha256_table(lonesnake_script_path)
    return get_latest_patch_versions(
        [
            version
            for version in collect_all_pythondotorg_versions()
            if str(version) in checksums
        ]
    )


def find_prog_version(filepath: str) -> SemanticVersion:
    with open(filepath, "r") as file:
        for line in file:
            prog_version_match = re.search(
                r'readonly PROG_VERSION="(\d+)\.(\d+)\.(\d+)"', line
            )
            if prog_version_match:
                major, minor, patch = map(int, prog_version_match.groups())
                return SemanticVersion(major=major, minor=minor, patch=patch)

    raise ValueError("Version line not found in the file")


def collect_lonesnake_versions(
    lonesnake_script_path: str,
) -> dict[str, SemanticVersion]:
    pattern = re.compile(r'readonly LATEST_PATCH_CP3(\d{1,2})="(\d+)"')
    minor_to_patch = {}
    with open(lonesnake_script_path) as lonesnake_script_file:
        for line in lonesnake_script_file:
            latest_patch_match = pattern.match(line.strip())
            if latest_patch_match:
                minor_version_code = latest_patch_match.group(1)
                patch_version = int(latest_patch_match.group(2))
                minor_version_number = int(minor_version_code)
                minor_version_str = f"3.{minor_version_number}"
                cpython_version = SemanticVersion(
                    major=3, minor=minor_version_number, patch=patch_version
                )
                minor_to_patch[minor_version_str] = cpython_version

    return minor_to_patch


def overwrite_latest_patch_block(
    lonesnake_script_path: str, pythondotorg_patch_versions: dict[str, SemanticVersion]
) -> None:
    latest_patch_block = dedent(
        f"""
        # Latest patch version number for each supported Python minor version
        readonly LATEST_PATCH_CP37="{pythondotorg_patch_versions['3.7'].patch}"
        readonly LATEST_PATCH_CP38="{pythondotorg_patch_versions['3.8'].patch}"
        readonly LATEST_PATCH_CP39="{pythondotorg_patch_versions['3.9'].patch}"
        readonly LATEST_PATCH_CP310="{pythondotorg_patch_versions['3.10'].patch}"
        readonly LATEST_PATCH_CP311="{pythondotorg_patch_versions['3.11'].patch}"
        readonly LATEST_PATCH_CP312="{pythondotorg_patch_versions['3.12'].patch}"
        readonly LATEST_PATCH_CP313="{pythondotorg_patch_versions['3.13'].patch}"
        readonly LATEST_PATCH_CP314="{pythondotorg_patch_versions['3.14'].patch}"
    """
    ).strip()

    # Replace the old block with the new block
    pattern = (
        r"# Latest patch version number for each supported Python minor version\n"
        r'(readonly LATEST_PATCH_CP\d+="\d+"\n)+'
    )

    with open(lonesnake_script_path, "r+") as lonesnake_script_file:
        lonesnake_script_content = lonesnake_script_file.read()
        lonesnake_script_file.truncate(0)
        lonesnake_script_file.seek(0)
        updated_content = re.sub(
            pattern, f"{latest_patch_block}\n", lonesnake_script_content
        )
        lonesnake_script_file.write(updated_content)


def determine_required_cpython_patch_updates(
    pythondotorg_versions: dict[str, SemanticVersion],
    lonesnake_versions: dict[str, SemanticVersion],
) -> list[tuple[str, SemanticVersion, SemanticVersion]]:
    required_updates = []
    for minor_version, lonesnake_version in lonesnake_versions.items():
        if minor_version not in pythondotorg_versions:
            raise RuntimeError(
                f"Could not find minor version '{minor_version}' in python.org "
                f"patch versions: {pythondotorg_versions}"
            )

        pythondotorg_version = pythondotorg_versions[minor_version]

        if pythondotorg_version > lonesnake_version:
            required_updates.append(
                (minor_version, lonesnake_version, pythondotorg_version)
            )

    return required_updates


def collect_all_pythondotorg_versions() -> list[SemanticVersion]:
    downloads_html_response = requests.get(
        PYTHON_DOWNLOADS_URL, timeout=DOWNLOAD_TIMEOUT_SECONDS
    )
    downloads_html_response.raise_for_status()

    return [
        version
        for version in extract_versions(downloads_html_response.text)
        if version.major == 3 and version.minor >= 7
    ]


def read_sha256_table(lonesnake_script_path: str) -> dict[str, str]:
    checksums: dict[str, str] = {}
    with open(lonesnake_script_path) as lonesnake_script_file:
        inside_table = False
        for line in lonesnake_script_file:
            stripped_line = line.strip()
            if stripped_line == SHA256_TABLE_BEGIN_MARKER:
                inside_table = True
                continue
            if stripped_line == SHA256_TABLE_END_MARKER:
                break
            if not inside_table:
                continue

            entry_match = re.match(r"^(\d+\.\d+\.\d+) ([0-9a-f]{64})$", stripped_line)
            if entry_match:
                checksums[entry_match.group(1)] = entry_match.group(2)

    return checksums


def write_sha256_table(lonesnake_script_path: str, checksums: dict[str, str]) -> None:
    sorted_versions = sorted(checksums, key=lambda version: parse_prog_version(version))
    table_lines = "\n".join(
        f"{version} {checksums[version]}" for version in sorted_versions
    )
    table_block = (
        f"{SHA256_TABLE_BEGIN_MARKER}\n"
        f'readonly CPYTHON_SHA256_TABLE="\\\n'
        f"{table_lines}\n"
        f'"\n'
        f"{SHA256_TABLE_END_MARKER}"
    )

    pattern = re.compile(
        rf"{re.escape(SHA256_TABLE_BEGIN_MARKER)}.*?"
        rf"{re.escape(SHA256_TABLE_END_MARKER)}",
        re.DOTALL,
    )
    with open(lonesnake_script_path, "r+") as lonesnake_script_file:
        lonesnake_script_content = lonesnake_script_file.read()
        if not pattern.search(lonesnake_script_content):
            raise RuntimeError(
                f"Could not find the checksum table markers in "
                f"'{lonesnake_script_path}'."
            )
        lonesnake_script_file.truncate(0)
        lonesnake_script_file.seek(0)
        lonesnake_script_file.write(
            pattern.sub(lambda _: table_block, lonesnake_script_content, count=1)
        )


def overwrite_sha256_table(lonesnake_script_path: str) -> None:
    checksums = read_sha256_table(lonesnake_script_path)
    all_versions = collect_all_pythondotorg_versions()
    missing_versions = [
        version for version in all_versions if str(version) not in checksums
    ]

    if not missing_versions:
        print(f"The checksum table already covers the {len(checksums)} releases.")
        return

    print(f"Computing the checksum of {len(missing_versions)} CPython releases...")
    failed_versions = []
    for version in missing_versions:
        # A release that cannot be verified is left out of the table, but it
        # must not prevent the other ones from being published.
        try:
            checksums[str(version)] = compute_verified_sha256(version)
        except Exception as error:
            print(f"  {version}: NOT ADDED, {error}", file=sys.stderr)
            failed_versions.append(str(version))
            continue
        write_sha256_table(lonesnake_script_path, checksums)

    print(f"The checksum table now covers {len(checksums)} releases.")
    if failed_versions:
        print(
            "The following releases could not be verified, so they were not "
            f"added to the checksum table: {', '.join(failed_versions)}",
            file=sys.stderr,
        )
        raise SystemExit(1)


def compute_verified_sha256(version: SemanticVersion) -> str:
    tarball_url = f"{PYTHON_FTP_URL}/{version}/Python-{version}.tgz"
    with tempfile.TemporaryDirectory() as work_dir:
        tarball_path = os.path.join(work_dir, f"Python-{version}.tgz")
        download_file(tarball_url, tarball_path)

        bundle_path = os.path.join(work_dir, f"Python-{version}.tgz.sigstore")
        if (version.major, version.minor, version.patch) >= FIRST_SIGSTORE_VERSION:
            download_file(f"{tarball_url}.sigstore", bundle_path)
            verify_sigstore_bundle(tarball_path, bundle_path)
            verification_note = "signature verified"
        else:
            # Sigstore did not exist yet for these releases, which are all
            # end-of-life. Their checksum is recorded as served over TLS.
            verification_note = "no signature published, TLS only"

        sha256 = hashlib.sha256()
        with open(tarball_path, "rb") as tarball_file:
            for chunk in iter(lambda: tarball_file.read(1024 * 1024), b""):
                sha256.update(chunk)

    checksum = sha256.hexdigest()
    print(f"  {version}: {checksum} ({verification_note})")
    return checksum


def download_file(url: str, destination_path: str) -> None:
    for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
        try:
            with requests.get(
                url, stream=True, timeout=DOWNLOAD_TIMEOUT_SECONDS
            ) as response:
                response.raise_for_status()
                with open(destination_path, "wb") as destination_file:
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        destination_file.write(chunk)
            return
        except requests.RequestException:
            if attempt == DOWNLOAD_ATTEMPTS:
                raise
            time.sleep(2**attempt)


def verify_sigstore_bundle(tarball_path: str, bundle_path: str) -> None:
    identity, issuer = extract_bundle_signer(bundle_path)
    if (identity, issuer) not in ACCEPTED_SIGNER_IDENTITIES:
        raise RuntimeError(
            f"The bundle '{bundle_path}' was signed by '{identity}' through "
            f"'{issuer}', who is not a known CPython release manager. Check "
            f"who signed this release on 'python.org' before adding them to "
            f"ACCEPTED_SIGNER_IDENTITIES."
        )

    subprocess.run(
        [
            "sigstore",
            "verify",
            "identity",
            "--bundle",
            bundle_path,
            "--cert-identity",
            identity,
            "--cert-oidc-issuer",
            issuer,
            tarball_path,
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )


def extract_bundle_signer(bundle_path: str) -> tuple[str, str]:
    # Imported here because only this command needs it. It comes with the
    # 'sigstore' package.
    from cryptography import x509

    with open(bundle_path) as bundle_file:
        bundle = json.load(bundle_file)

    verification_material = bundle["verificationMaterial"]
    if "certificate" in verification_material:
        certificate_bytes = verification_material["certificate"]["rawBytes"]
    else:
        certificate_bytes = verification_material["x509CertificateChain"][
            "certificates"
        ][0]["rawBytes"]

    certificate = x509.load_der_x509_certificate(base64.b64decode(certificate_bytes))
    subject_alternative_name = certificate.extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    ).value
    identities = subject_alternative_name.get_values_for_type(x509.RFC822Name)
    if not identities:
        raise RuntimeError(f"No signer e-mail address in '{bundle_path}'.")

    raw_extensions = {
        extension.oid.dotted_string: extension.value.value
        for extension in certificate.extensions
        if isinstance(extension.value, x509.UnrecognizedExtension)
    }
    issuer = ""
    if FULCIO_ISSUER_OID in raw_extensions:
        # The value is a DER-encoded UTF8 string: a tag byte, a length byte,
        # then the issuer itself.
        issuer = raw_extensions[FULCIO_ISSUER_OID][2:].decode("utf-8")
    elif FULCIO_LEGACY_ISSUER_OID in raw_extensions:
        # The value is the issuer itself, without any DER encoding.
        issuer = raw_extensions[FULCIO_LEGACY_ISSUER_OID].decode("utf-8")

    if not issuer:
        raise RuntimeError(f"No OIDC issuer in '{bundle_path}'.")

    return identities[0], issuer


def overwrite_sha256sums(sha256sums_path: str, lonesnake_script_path: str) -> None:
    # The checksum has to be computed once the script is final, in other words
    # after its PROG_VERSION was bumped.
    with open(lonesnake_script_path, "rb") as lonesnake_script_file:
        checksum = hashlib.sha256(lonesnake_script_file.read()).hexdigest()

    with open(sha256sums_path, "w") as sha256sums_file:
        sha256sums_file.write(f"{checksum}  {lonesnake_script_path}\n")

    print(f"{checksum}  {lonesnake_script_path}")


def check_sha256_table(lonesnake_script_path: str) -> None:
    checksums = read_sha256_table(lonesnake_script_path)
    latest_patch_versions = collect_lonesnake_versions(lonesnake_script_path)

    missing_versions = [
        str(version)
        for version in latest_patch_versions.values()
        if str(version) not in checksums
    ]
    if missing_versions:
        print(
            "The following versions are advertised by the lonesnake script "
            "but are missing from its checksum table, so it would refuse to "
            f"install them: {', '.join(missing_versions)}",
            file=sys.stderr,
        )
        raise SystemExit(1)

    print(
        f"The checksum table covers the {len(latest_patch_versions)} advertised "
        f"versions, and {len(checksums)} releases in total."
    )


def overwrite_scripts_prog_version(
    lonesnake_script_path: str,
    lonesnake_kit_script_path: str,
    new_lonesnake_prog_version: SemanticVersion,
) -> None:
    for script_path in [lonesnake_script_path, lonesnake_kit_script_path]:
        with open(script_path, "r+") as script_file:
            lonesnake_script_content = script_file.read()
            script_file.truncate(0)
            script_file.seek(0)
            script_file.write(
                re.sub(
                    r"readonly PROG_VERSION=\"[0-9]+.[0-9]+.[0-9]+\"",
                    f'readonly PROG_VERSION="{new_lonesnake_prog_version}"',
                    lonesnake_script_content,
                )
            )


def overwrite_readme_prog_version(
    readme_path: str, new_lonesnake_prog_version: SemanticVersion
) -> None:
    github_repo_raw_prefix = "https://raw.githubusercontent.com/pwalch/lonesnake"
    with open(readme_path, "r+") as readme_file:
        readme_content = readme_file.read()
        readme_file.truncate(0)
        readme_file.seek(0)
        readme_file.write(
            re.sub(
                rf"{github_repo_raw_prefix}/[0-9]+.[0-9]+.[0-9]+",
                rf"{github_repo_raw_prefix}/{new_lonesnake_prog_version}",
                readme_content,
            )
        )


if __name__ == "__main__":
    main()
