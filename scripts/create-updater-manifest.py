import json
import os
import sys
from pathlib import Path
from urllib.parse import quote


root = Path(sys.argv[1])
tag = sys.argv[2]
repository = sys.argv[3]
version = tag.removeprefix("v")
platforms = {}

for artifact_dir, target, pattern, required in (
    ("macos-arm64", "darwin-aarch64", "*.app.tar.gz", False),
    ("macos-x64", "darwin-x86_64", "*.app.tar.gz", True),
    ("linux-x64", "linux-x86_64", "*.AppImage", True),
    ("windows-x64", "windows-x86_64", "*-setup.exe", False),
):
    bundles = list((root / artifact_dir).rglob(pattern))
    if not bundles and not required:
        continue
    if len(bundles) != 1:
        raise SystemExit(f"Expected one updater bundle for {target}; found {len(bundles)}")
    bundle = bundles[0]
    signature_path = Path(f"{bundle}.sig")
    if not signature_path.is_file():
        raise SystemExit(f"Missing signature for {target}: {signature_path}")
    if target.startswith("darwin-"):
        architecture = "macos-arm64" if target == "darwin-aarch64" else "macos-x64"
        suffix = f"-{architecture}.app.tar.gz"
        if not bundle.name.endswith(suffix):
            renamed_bundle = bundle.with_name(bundle.name.replace(".app.tar.gz", suffix))
            signature_path.rename(Path(f"{renamed_bundle}.sig"))
            bundle.rename(renamed_bundle)
            bundle = renamed_bundle
            signature_path = Path(f"{bundle}.sig")
    asset = quote(bundle.name.replace(" ", "."), safe="-_.")
    platforms[target] = {
        "url": f"https://github.com/{repository}/releases/download/{tag}/{asset}",
        "signature": signature_path.read_text(encoding="utf-8").strip(),
    }

manifest_path = root / "latest.json"
if manifest_path.exists():
    platforms = json.loads(manifest_path.read_text(encoding="utf-8")).get("platforms", {}) | platforms

manifest = {"version": version, "notes": f"Nominatif Analyst {version}", "platforms": platforms}
manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
