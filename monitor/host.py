"""Which computer this is. Everything that differs between Windows and a Mac starts here."""
import sys

MAC = sys.platform == "darwin"
NAME = "Mac" if MAC else "Windows"
SYSTEM = "macOS" if MAC else "Windows"
TASKS = "Activity Monitor" if MAC else "Task Manager"
PANEL = "floating panel" if MAC else "panel"           # what the small pane with the readings is called there
VM_LABEL = "Virtual machine" if MAC else "vmmemWSL"     # the one line that hides everything inside
