"""Freeze app-owned binaries and wheels into a self-contained CPython distribution."""
from __future__ import annotations

from pathlib import Path
import json
import shutil
import sys
import zipfile

work=Path(__file__).resolve().parent
portable=work / "python"
app=work.parents[3]
runtime=app/"runtime/python"
site=app/".venv/Lib/site-packages"
wheel=app/"wheelhouse/python_multipart-0.0.33-py3-none-any.whl"
dependencies=[
    "fastapi", "uvicorn", "starlette", "pydantic", "pydantic_core", "click",
    "colorama", "anyio", "idna", "annotated_doc", "annotated_types", "h11",
    "typing_extensions", "typing_inspection", "opentelemetry_api",
]
if not runtime.exists() or sys.version_info[:2]!=(3,12):
    raise RuntimeError("Use application CPython 3.12")
portable.mkdir(exist_ok=True)
known=set()
def put(source,relative):
    dest=portable/relative
    assert source.is_file() and dest.resolve().is_relative_to(portable)
    dest.parent.mkdir(exist_ok=True,parents=True)
    shutil.copyfile(source,dest)
    known.add(dest)

for name in ("python.exe","python312.dll","python3.dll","vcruntime140.dll","vcruntime140_1.dll","LICENSE.txt"):
    put(runtime/name,name)
exclude_dll=("_tkinter","_ctypes_test","_test","tcl","tk86","_msi","_wmi","winsound","_sqlite3","sqlite3")
for p in sorted((runtime/"DLLs").iterdir()):
    if p.is_file() and not p.name.startswith(exclude_dll):
        put(p,"DLLs/"+p.name)
pth=portable/"python312._pth"
pth.write_bytes(b"python312.zip\r\nDLLs\r\n.\r\npackages.zip\r\n")
known.add(pth)
def files(path):
    for p in sorted(path.rglob("*")):
        if not p.is_file() or p.is_symlink() or "__pycache__" in p.parts or p.suffix in {".pyc",".pyo"}: continue
        yield p
def compressed(name):
    path=portable/name
    known.add(path)
    return zipfile.ZipFile(path,"w",zipfile.ZIP_DEFLATED,compresslevel=6)
def add(z,path,data):
    if ".." in Path(path).parts or Path(path).is_absolute() or "\\" in path:
        raise ValueError(path)
    directories=list(Path(path).parents)[:-1]
    for d in reversed(directories):
        name=d.as_posix()+"/"
        if name not in z.NameToInfo:
            z.writestr(name,b"",compress_type=zipfile.ZIP_STORED)
    assert path not in z.NameToInfo, path
    z.writestr(path,data)
stdlib=runtime/"Lib"
exclude_modules={"ensurepip","site-packages","tkinter","idlelib","turtledemo","lib2to3","test",
    "turtle.py","venv","unittest","msilib","sqlite3","curses","pydoc_data","distutils","_pyrepl","__phello__"}
with compressed("python312.zip") as z:
    for p in files(stdlib):
        name=p.relative_to(stdlib)
        if name.parts[0] in exclude_modules or p.suffix!=".py": continue
        add(z,name.as_posix(),p.read_bytes())

with compressed("packages.zip") as z:
    for library in dependencies:
        info,=site.glob(library+"-*.dist-info")
        for p in files(info):
            if p.name in {"direct_url.json","INSTALLER","REQUESTED"}: continue
            add(z,p.relative_to(site).as_posix(),p.read_bytes())
        package=site/("opentelemetry" if library=="opentelemetry_api" else library)
        if library=="typing_extensions":
            package=package.with_suffix(".py")
        for p in files(package) if package.is_dir() else (package,):
            rel=p.relative_to(site).as_posix()
            if library=="pydantic_core" and p.suffix in {".py",".pyd"}:
                put(p,rel)
            else:
                add(z,rel,p.read_bytes())
    with zipfile.ZipFile(wheel) as whl:
        assert whl.testzip() is None
        for p in whl.namelist():
            if not p.endswith("/"): add(z,p,whl.read(p))
    for info in sorted(n for n in z.NameToInfo if n.endswith(".dist-info/")):
        assert info+"METADATA" in z.NameToInfo and any("LICENSE" in n.upper() for n in z.NameToInfo if n.startswith(info)),info

for z in portable.glob("*.zip"):
    with zipfile.ZipFile(z) as f:assert f.testzip() is None
extra=set(files(portable))-known
if extra:raise ValueError(extra)
print("Portable",portable,len(known),sum(f.stat().st_size for f in known))
