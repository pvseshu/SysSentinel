# Software inside SysSentinel

| Part | License |
| --- | --- |
| [Qt](https://www.qt.io) and [PySide6](https://doc.qt.io/qtforpython-6/) | [LGPL version 3](https://www.gnu.org/licenses/lgpl-3.0.html). Unchanged; the source is at [code.qt.io](https://code.qt.io). |
| [Python](https://www.python.org) | [PSF License](https://docs.python.org/3/license.html) |
| [psutil](https://github.com/giampaolo/psutil) | [BSD 3-Clause](https://github.com/giampaolo/psutil/blob/master/LICENSE) |
| [Fluent UI System Icons](https://github.com/microsoft/fluentui-system-icons) | MIT, see `assets/icons-LICENSE.txt` |
| [PyInstaller](https://pyinstaller.org) start program | [GPL with an exception](https://pyinstaller.org/en/stable/license.html) that allows any use |

To use another version of Qt or PySide6, change `requirements.txt` and build the program again with `build.ps1` or
`build_mac.sh`.
