"""Writes what Windows shows about the program under Properties > Details. build.ps1 calls it."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from monitor.about import AUTHOR, VERSION  # noqa: E402

numbers = tuple(int(n) for n in VERSION.split(".")) + (0,)
facts = {"CompanyName": AUTHOR, "FileDescription": "SysSentinel", "FileVersion": VERSION, "ProductName": "SysSentinel",
         "ProductVersion": VERSION, "OriginalFilename": "SysSentinel.exe", "LegalCopyright": f"(c) 2026 {AUTHOR}, MIT license"}
out = Path(sys.argv[1])
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [{', '.join(f"StringStruct({k!r}, {v!r})" for k, v in facts.items())}])]),
        VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""", "utf-8")
