"""Verify the installable archive against the reviewed source before running it."""

import argparse
import hashlib
from pathlib import Path
from zipfile import ZipFile

import yaml

ROOT = Path(__file__).resolve().parents[1]
PROVIDER = "provider/deepseek_pricing.yaml"
ALLOWED = {
    "manifest.yaml",
    "main.py",
    "requirements.txt",
    ".difyignore",
    "LICENSE",
    "NOTICE",
    "README.md",
    "readme/README_zh_Hans.md",
    "PRIVACY.md",
    "_assets/icon.svg",
    PROVIDER,
    "provider/deepseek_pricing.py",
    "models/pricing.py",
    "models/catalog.py",
    "models/rates.py",
    "models/llm/__init__.py",
    "models/llm/_metadata.py",
    "models/llm/_stream.py",
    "models/llm/_position.yaml",
    "models/llm/llm.py",
    "models/llm/deepseek-flash.yaml",
    "models/llm/deepseek-v4-pro.yaml",
    "models/llm/deepseek-v4-flash.yaml",
    "models/llm/deepseek-v4-flash-vision-exp.yaml",
}


def check(package, signed=False):
    with ZipFile(package) as archive:
        files = set(archive.namelist())
        expected = ALLOWED | ({".verification.dify.json"} if signed else set())
        if files != expected or len(files) != len(archive.namelist()) or archive.testzip():
            raise ValueError(f"Review package entries: {files ^ expected}")
        for entry in files & ALLOWED:
            if archive.read(entry) != (ROOT / entry).read_bytes():
                raise ValueError(f"Different from source: {entry}")
        meta = yaml.safe_load(archive.read("manifest.yaml"))
        config = yaml.safe_load(archive.read(PROVIDER))
        if (meta["author"], meta["name"], config["provider"]) != (
            "xiaolvtongxue-zt",
            "deepseek_pricing",
            "deepseek_pricing",
        ) or meta["plugins"] != {"models": [PROVIDER]}:
            raise ValueError("Incorrect identity")
        code = config["extra"]["python"]
        if code["provider_source"] not in files or code["model_sources"] != ["models/llm/llm.py"]:
            raise ValueError("Broken entry point")
        print(
            f"{meta['name']} {meta['version']}, {len(ALLOWED)} matching files, SHA256",
            hashlib.sha256(package.read_bytes()).hexdigest(),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument(
        "--signed", action="store_true", help="Check signed file layout. Verify the key separately."
    )
    args = parser.parse_args()
    check(args.package, args.signed)
