"""Assemble an allowlisted offline payload. This never walks user data directories."""
import importlib.metadata
import shutil
import sys
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
stage = Path(sys.argv[1]).resolve()
deps = root / "_work/deps"
runtime = stage / "runtime"
backend = stage / "backend"
if sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32:
    sys.exit("Build with a 64-bit CPython 3.12 venv")
if stage.parent != root / "_work" or not (stage / "ChatInsight.exe").exists():
    sys.exit("Expected a published win-x64 app under _work/")
runtime.mkdir(exist_ok=True)
backend.mkdir(exist_ok=True)
with zipfile.ZipFile(deps / "python312.zip") as bundle:
    bundle.extractall(runtime)
# Do not add the working directory, user site, environment, .pth files or the system interpreter.
(runtime / "python312._pth").write_text("python312.zip\n.\npackages\n..\\backend\n", encoding="ascii")
packages = runtime / "packages"
packages.mkdir(exist_ok=True)
for dist_name, module in {
    "blinker":"blinker", "certifi":"certifi", "charset-normalizer":"charset_normalizer", "click":"click",
    "Flask":"flask", "idna":"idna", "itsdangerous":"itsdangerous", "jieba":"jieba", "jinja2":"jinja2",
    "MarkupSafe":"markupsafe", "psutil":"psutil", "requests":"requests", "urllib3":"urllib3", "werkzeug":"werkzeug"
}.items():
    dist = importlib.metadata.distribution(dist_name)
    for rel in dist.files:
        if rel.parts[0] != module and not rel.parts[0].endswith(".dist-info"):
            continue
        if "__pycache__" in rel.parts or rel.name in {"RECORD","direct_url.json","REQUESTED","INSTALLER"}:
            continue
        out = packages / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(dist.locate_file(rel), out)
    print(dist.name, dist.version)

for name in ["analyzers","core","parsers","processors","reports","utils","web"]:
    (backend / name).mkdir(exist_ok=True)
    for source in (root / name).glob("*.py"):
        shutil.copyfile(source, backend / name / source.name)
for name in ["cli.py","desktop_server.py","ai_config.py","EXPORT_JSON_USAGE.md","cdn.js"]:
    shutil.copyfile(root / name, backend / name)
for name in ["templates","static"]:
    shutil.copytree(root / name, backend / name, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__","*.log","*.db","*.bak","*.tmp"))
for name in ["LICENSE","THIRD_PARTY_NOTICES.md","docs/CLI.md","docs/INSTALL.md"]:
    shutil.copyfile(root / name, stage / Path(name).name)
shutil.copyfile(root / "packaging/installed.cmd", stage / "chat-insight.cmd")
for license_file in ["jieba-license.txt","zh-license.txt"]:
    if (deps / license_file).exists():
        shutil.copyfile(deps / license_file, stage / license_file)
wv = next((deps / "fixed").glob("Microsoft.WebView2.FixedVersionRuntime.*.x64"))
if not (stage / "WebView2/msedgewebview2.exe").is_file():
    shutil.copytree(wv, stage / "WebView2", dirs_exist_ok=True)
for file in stage.rglob("*"):
    if file == packages / 'certifi/cacert.pem':
        continue
    if file.name.lower() in {"config.json","ai_config.json","ai_prompts.json",".env"} or file.suffix.lower() in {".db",".sqlite",".log",".pem",".key"}:
        raise RuntimeError(f"Unexpected user data in payload: {file}")
