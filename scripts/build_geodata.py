#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build, verify and package IPCalcDuo GeoLite data for a rolling GitHub Release."""

import argparse
import datetime as dt
import hashlib
import json
import os
import random
import struct
import zipfile
import zlib
from pathlib import Path

import maxminddb

FILES = [
    "country.bin", "cn.bin", "asn.bin", "asnorg.bin",
    "dict-country.txt", "dict-cnregion.txt", "dict-cncity.txt", "dict-org.txt",
]
ATTRIBUTION = (
    "This product includes GeoLite Data created by MaxMind, "
    "available from https://www.maxmind.com."
)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def open_db(path):
    """Use the native reader on ASCII CI paths; fall back for Unicode local paths."""
    try:
        return maxminddb.open_database(str(path))
    except FileNotFoundError:
        from maxminddb.reader import Reader
        return Reader(str(path))


def int2ip(value):
    return "%d.%d.%d.%d" % (
        (value >> 24) & 255, (value >> 16) & 255,
        (value >> 8) & 255, value & 255,
    )


def walk(reader):
    ip = 0
    while ip <= 0xFFFFFFFF:
        rec, prefix_len = reader.get_with_prefix_len(int2ip(ip))
        if prefix_len <= 0 or prefix_len > 32:
            prefix_len = 32
        end = ip | ((1 << (32 - prefix_len)) - 1)
        yield ip, end, rec
        if end >= 0xFFFFFFFF:
            break
        ip = end + 1


def zname(record):
    if not record or not record.get("names"):
        return ""
    names = record["names"]
    return names.get("zh-CN") or names.get("en") or ""


def merge(segments):
    result = []
    previous_key = object()
    for start, end, key in segments:
        if result and previous_key == key and result[-1][1] + 1 == start:
            result[-1][1] = end
        else:
            result.append([start, end, key])
        previous_key = key
    return result


def varint(value):
    result = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            result.append(byte | 0x80)
        else:
            result.append(byte)
            return bytes(result)


class BlockWriter:
    """Delta segments: [gap varint, len varint, payload...], indexed per 1024 segments."""

    def __init__(self, payload_fn):
        self.payload_fn = payload_fn
        self.blocks = []
        self.stream = bytearray()
        self.count = 0
        self.previous_end = -1

    def add(self, start, end, key):
        if start < 0 or end < start or end > 0xFFFFFFFF:
            raise ValueError("Invalid IPv4 segment")
        if self.count % 1024 == 0:
            self.blocks.append((start, len(self.stream)))
        gap = start - self.previous_end - 1
        if gap < 0:
            gap = 0
        self.stream += varint(gap)
        self.stream += varint(end - start)
        self.stream += self.payload_fn(key)
        self.previous_end = end
        self.count += 1

    def finish(self, path):
        with open(path, "wb") as f:
            f.write(struct.pack("<II", self.count, len(self.blocks)))
            for start, offset in self.blocks:
                f.write(struct.pack("<II", start, offset))
            f.write(self.stream)


def generate(city_path, asn_path, output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)
    city = open_db(city_path)
    try:
        city_epoch = int(city.metadata().build_epoch)
        raw = []
        country_names = {}
        for start, end, record in walk(city):
            if record is None:
                raw.append((start, end, None))
                continue
            country = record.get("country") or {}
            iso = country.get("iso_code") or ""
            if iso and iso not in country_names:
                country_names[iso] = zname(country) or iso
            region_name = city_name = None
            if iso == "CN":
                subdivisions = record.get("subdivisions") or []
                if subdivisions:
                    region_name = zname(subdivisions[0]) or None
                city_name = zname(record.get("city")) or None
            raw.append((start, end, (iso, region_name, city_name)))
    finally:
        city.close()

    segments = merge(raw)
    if not segments or segments[0][0] != 0 or segments[-1][1] != 0xFFFFFFFF:
        raise RuntimeError("Country table does not cover the full IPv4 space")

    country_dict = {}
    countries = [("?", "?")]
    for _, _, key in segments:
        iso = key[0] if key else ""
        if iso and iso not in country_dict:
            country_dict[iso] = len(countries)
            countries.append((iso, country_names.get(iso, iso)))
    write_text(
        output_dir / "dict-country.txt",
        "".join("%s\t%s\n" % (iso, name) for iso, name in countries),
    )
    writer = BlockWriter(lambda key: varint(country_dict.get(key[0] if key else "", 0)))
    for start, end, key in segments:
        writer.add(start, end, key)
    writer.finish(output_dir / "country.bin")

    cn_segments = [
        (start, end, key[1], key[2])
        for start, end, key in segments if key and key[0] == "CN"
    ]
    region_dict, regions = {}, ["?"]
    city_dict, cities = {}, ["?"]
    for _, _, region, city_name in cn_segments:
        if region and region not in region_dict:
            region_dict[region] = len(regions)
            regions.append(region)
        if city_name and city_name not in city_dict:
            city_dict[city_name] = len(cities)
            cities.append(city_name)
    write_text(output_dir / "dict-cnregion.txt", "\n".join(regions))
    write_text(output_dir / "dict-cncity.txt", "\n".join(cities))
    writer = BlockWriter(
        lambda rc: varint(region_dict.get(rc[0], 0)) + varint(city_dict.get(rc[1], 0))
    )
    for start, end, region, city_name in cn_segments:
        writer.add(start, end, (region, city_name))
    writer.finish(output_dir / "cn.bin")

    asn = open_db(asn_path)
    try:
        asn_epoch = int(asn.metadata().build_epoch)
        asn_raw = []
        for start, end, record in walk(asn):
            if record is None:
                asn_raw.append((start, end, None))
            else:
                asn_raw.append((start, end, (
                    record.get("autonomous_system_number"),
                    record.get("autonomous_system_organization") or "",
                )))
    finally:
        asn.close()

    asn_segments = merge(asn_raw)
    if not asn_segments or asn_segments[0][0] != 0 or asn_segments[-1][1] != 0xFFFFFFFF:
        raise RuntimeError("ASN table does not cover the full IPv4 space")

    asn_keys, asn_list = {}, []
    for _, _, key in asn_segments:
        if key and key[0] is not None and key not in asn_keys:
            asn_keys[key] = len(asn_list) + 1
            asn_list.append(key)
    org_dict, orgs = {}, ["?"]
    for _, org_name in asn_list:
        if org_name and org_name not in org_dict:
            org_dict[org_name] = len(orgs)
            orgs.append(org_name)
    write_text(output_dir / "dict-org.txt", "\n".join(orgs))
    with open(output_dir / "asnorg.bin", "wb") as f:
        f.write(struct.pack("<I", len(asn_list)))
        for asn_number, org_name in asn_list:
            f.write(struct.pack("<II", asn_number, org_dict.get(org_name, 0)))
    writer = BlockWriter(lambda key: varint(asn_keys.get(key, 0)))
    for start, end, key in asn_segments:
        writer.add(start, end, key)
    writer.finish(output_dir / "asn.bin")

    for name in FILES:
        path = output_dir / name
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError("Missing or empty output: " + name)

    return {
        "city_epoch": city_epoch,
        "asn_epoch": asn_epoch,
        "country_segments": len(segments),
        "cn_segments": len(cn_segments),
        "asn_segments": len(asn_segments),
        "regions": len(regions) - 1,
        "cities": len(cities) - 1,
        "asn_entries": len(asn_list),
    }


def read_varint(data, offset):
    result = shift = 0
    while True:
        if offset >= len(data) or shift > 28:
            raise ValueError("Invalid varint")
        byte = data[offset]
        offset += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, offset
        shift += 7


class Table:
    def __init__(self, path):
        self.data = path.read_bytes()
        if len(self.data) < 8:
            raise ValueError("Truncated table: " + path.name)
        self.count, self.block_count = struct.unpack_from("<II", self.data, 0)
        if self.block_count == 0:
            raise ValueError("Empty table index: " + path.name)
        expected_index_end = 8 + self.block_count * 8
        if expected_index_end > len(self.data):
            raise ValueError("Truncated table index: " + path.name)
        self.blocks = struct.unpack_from("<%dI" % (self.block_count * 2), self.data, 8)
        self.stream_base = expected_index_end

    def lookup(self, ip, payload_count):
        low, high = 0, self.block_count - 1
        while low < high:
            middle = (low + high + 1) // 2
            if self.blocks[middle * 2] <= ip:
                low = middle
            else:
                high = middle - 1
        offset = self.stream_base + self.blocks[low * 2 + 1]
        gap, offset = read_varint(self.data, offset)
        previous_end = self.blocks[low * 2] - gap - 1
        for _ in range(1024):
            length, offset = read_varint(self.data, offset)
            payload = []
            for _ in range(payload_count):
                value, offset = read_varint(self.data, offset)
                payload.append(value)
            start = previous_end + 1 + gap
            end = start + length
            if ip < start:
                return None
            if ip <= end:
                return start, end, payload
            previous_end = end
            gap, offset = read_varint(self.data, offset)
        return None


def verify(city_path, asn_path, output_dir, samples):
    country_table = Table(output_dir / "country.bin")
    cn_table = Table(output_dir / "cn.bin")
    asn_table = Table(output_dir / "asn.bin")
    asn_data = (output_dir / "asnorg.bin").read_bytes()
    asn_count = struct.unpack_from("<I", asn_data, 0)[0]
    country_dict = read_lines(output_dir / "dict-country.txt")
    region_dict = read_lines(output_dir / "dict-cnregion.txt")
    city_dict = read_lines(output_dir / "dict-cncity.txt")
    org_dict = read_lines(output_dir / "dict-org.txt")

    def asn_of(index):
        if index == 0:
            return None, None
        if index > asn_count:
            raise ValueError("ASN index out of range")
        return struct.unpack_from("<II", asn_data, 4 + (index - 1) * 8)

    random.seed(42)
    ips = [random.getrandbits(32) for _ in range(samples)]
    ips += [0x08080808, 0x72727272, 0xDFDFDFDF, 0x0164C0A8, 0xC0A80164, 0, 0xFFFFFFFF]
    city = open_db(city_path)
    asn = open_db(asn_path)
    bad_country = bad_asn = bad_cn = 0
    cn_samples = 0
    try:
        for ip in ips:
            text = int2ip(ip)
            original_city = city.get(text) or {}
            expected_country = (original_city.get("country") or {}).get("iso_code") or ""
            result = country_table.lookup(ip, 1)
            index = result[2][0] if result else 0
            actual_country = "" if index == 0 else country_dict[index].split("\t")[0]
            if actual_country != expected_country:
                bad_country += 1

            original_asn = asn.get(text) or {}
            expected_asn = original_asn.get("autonomous_system_number")
            result = asn_table.lookup(ip, 1)
            actual_asn, _ = asn_of(result[2][0]) if result else (None, None)
            if (actual_asn or 0) != (expected_asn or 0):
                bad_asn += 1

            if expected_country == "CN":
                cn_samples += 1
                subdivisions = original_city.get("subdivisions") or [{}]
                expected_region = (subdivisions[0].get("names") or {}).get("zh-CN", "")
                expected_city = ((original_city.get("city") or {}).get("names") or {}).get("zh-CN", "")
                result = cn_table.lookup(ip, 2)
                if result:
                    region_index, city_index = result[2]
                    actual_region = region_dict[region_index] if region_index < len(region_dict) else "?"
                    actual_city = city_dict[city_index] if city_index < len(city_dict) else "?"
                    actual_region = "" if actual_region == "?" else actual_region
                    actual_city = "" if actual_city == "?" else actual_city
                else:
                    actual_region = actual_city = ""
                if actual_region != expected_region or actual_city != expected_city:
                    bad_cn += 1
    finally:
        city.close()
        asn.close()

    print("Country mismatches: %d / %d" % (bad_country, len(ips)))
    print("ASN mismatches: %d / %d" % (bad_asn, len(ips)))
    print("CN region/city mismatches: %d / %d" % (bad_cn, cn_samples))
    if bad_country or bad_asn or bad_cn:
        raise RuntimeError("Generated data verification failed")


def read_lines(path):
    return path.read_text(encoding="utf-8").split("\n")


def iso_time(epoch):
    return dt.datetime.fromtimestamp(epoch, dt.timezone.utc).isoformat().replace("+00:00", "Z")


def package(output_dir, dist_dir, repository, source_repository, source_commit, metadata, city_path, asn_path):
    dist_dir.mkdir(parents=True, exist_ok=True)
    city_hash = sha256_file(city_path)
    asn_hash = sha256_file(asn_path)
    fingerprint = sha256_bytes((city_hash + ":" + asn_hash).encode("ascii"))
    latest_epoch = max(metadata["city_epoch"], metadata["asn_epoch"])
    version = dt.datetime.fromtimestamp(
        latest_epoch, dt.timezone.utc
    ).strftime("%Y%m%d") + "-" + fingerprint[:12]
    package_file = "data-" + version + ".zip"
    package_path = dist_dir / package_file

    timestamp = dt.datetime.fromtimestamp(latest_epoch, dt.timezone.utc)
    with zipfile.ZipFile(package_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name in FILES:
            info = zipfile.ZipInfo("geo/" + name, (
                timestamp.year, timestamp.month, timestamp.day,
                timestamp.hour, timestamp.minute, timestamp.second,
            ))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, (output_dir / name).read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)

    with zipfile.ZipFile(package_path) as z:
        if z.testzip() is not None:
            raise RuntimeError("ZIP integrity check failed")
        if set(z.namelist()) != {"geo/" + name for name in FILES}:
            raise RuntimeError("Unexpected package entries")

    package_hash = sha256_file(package_path)
    manifest = {
        "schemaVersion": 1,
        "version": version,
        "generatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "package": {
            "file": package_file,
            "url": "https://github.com/%s/releases/download/data-latest/%s" % (repository, package_file),
            "size": package_path.stat().st_size,
            "sha256": package_hash,
        },
        "files": [
            {
                "path": "geo/" + name,
                "size": (output_dir / name).stat().st_size,
                "sha256": sha256_file(output_dir / name),
            }
            for name in FILES
        ],
        "sources": {
            "city": {
                "edition": "GeoLite2-City",
                "repository": source_repository,
                "commit": source_commit,
                "downloadUrl": "https://raw.githubusercontent.com/%s/%s/GeoLite2-City.mmdb" % (source_repository, source_commit),
                "buildEpoch": metadata["city_epoch"],
                "buildUtc": iso_time(metadata["city_epoch"]),
                "sha256": city_hash,
            },
            "asn": {
                "edition": "GeoLite2-ASN",
                "repository": source_repository,
                "commit": source_commit,
                "downloadUrl": "https://raw.githubusercontent.com/%s/%s/GeoLite2-ASN.mmdb" % (source_repository, source_commit),
                "buildEpoch": metadata["asn_epoch"],
                "buildUtc": iso_time(metadata["asn_epoch"]),
                "sha256": asn_hash,
            },
        },
        "attribution": ATTRIBUTION,
        "modification": (
            "IPv4-only compact range tables; Chinese names preferred; "
            "country, China region/city and ASN fields retained."
        ),
    }
    write_text(dist_dir / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    write_text(dist_dir / (package_file + ".sha256"), package_hash + "  " + package_file + "\n")
    notes = [
        "# IPCalcDuo GeoLite data " + version,
        "",
        ATTRIBUTION,
        "",
        "GeoLite data is subject to the GeoLite EULA and CC BY-SA 4.0:",
        "- https://www.maxmind.com/en/geolite/eula",
        "- https://creativecommons.org/licenses/by-sa/4.0/",
        "",
        "This is an unofficial, IPv4-only compact data package for IPCalcDuo.",
        "Upstream distribution: https://github.com/%s/commit/%s" % (source_repository, source_commit),
        "City build: " + iso_time(metadata["city_epoch"]),
        "ASN build: " + iso_time(metadata["asn_epoch"]),
        "Package SHA-256: `" + package_hash + "`",
        "",
    ]
    write_text(dist_dir / "RELEASE.md", "\n".join(notes))

    compressed_total = sum(len(zlib.compress((output_dir / name).read_bytes(), 9)) for name in FILES)
    print("Country segments: %d; CN segments: %d; ASN segments: %d" % (
        metadata["country_segments"], metadata["cn_segments"], metadata["asn_segments"],
    ))
    print("Package: %s (%.2f MiB)" % (package_file, package_path.stat().st_size / 1048576))
    print("Estimated raw zlib total: %.2f MiB" % (compressed_total / 1048576))
    return manifest


def set_output(name, value):
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as f:
            f.write("%s=%s\n" % (name, value))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--dist", required=True, type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--source-repository", default="P3TERX/GeoLite.mmdb")
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--samples", type=int, default=3000)
    args = parser.parse_args()

    city_path = args.input / "GeoLite2-City.mmdb"
    asn_path = args.input / "GeoLite2-ASN.mmdb"
    if not city_path.is_file() or not asn_path.is_file():
        raise FileNotFoundError("GeoLite2-City.mmdb and GeoLite2-ASN.mmdb are required")
    if not args.repository or "/" not in args.repository:
        raise ValueError("--repository must be owner/name")
    if not args.source_repository or "/" not in args.source_repository:
        raise ValueError("--source-repository must be owner/name")
    if len(args.source_commit) != 40 or any(c not in "0123456789abcdef" for c in args.source_commit):
        raise ValueError("--source-commit must be a 40-character lowercase Git commit SHA")

    city_hash = sha256_file(city_path)
    asn_hash = sha256_file(asn_path)
    previous = None
    if args.previous and args.previous.is_file():
        try:
            with open(args.previous, encoding="utf-8") as f:
                previous = json.load(f)
            if previous.get("schemaVersion") != 1:
                previous = None
        except (OSError, ValueError):
            previous = None

    if previous:
        sources = previous.get("sources") or {}
        unchanged = (
            (sources.get("city") or {}).get("sha256") == city_hash
            and (sources.get("asn") or {}).get("sha256") == asn_hash
        )
        if unchanged:
            package_info = previous.get("package") or {}
            set_output("changed", "false")
            set_output("version", previous.get("version", ""))
            set_output("package_file", package_info.get("file", ""))
            print("Source MMDB hashes unchanged; generation and publication skipped.")
            return

    metadata = generate(city_path, asn_path, args.work)
    verify(city_path, asn_path, args.work, args.samples)
    manifest = package(
        args.work, args.dist, args.repository, args.source_repository, args.source_commit,
        metadata, city_path, asn_path,
    )
    set_output("changed", "true")
    set_output("version", manifest["version"])
    set_output("package_file", manifest["package"]["file"])


if __name__ == "__main__":
    main()
