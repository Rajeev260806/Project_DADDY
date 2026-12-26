from pathlib import Path

SHORTCUTS = {
    "desktop":   str(Path.home() / "Desktop"),
    "documents": str(Path.home() / "Documents"),
    "downloads": str(Path.home() / "Downloads"),
    "home":      str(Path.home()),
}

def resolve_path(folder: str) -> Path:
    folder = folder.strip()
    for alias, full_path in SHORTCUTS.items():
        if folder.lower().startswith(alias):
            remainder = folder[len(alias):].lstrip("/\\")
            if remainder:
                return Path(full_path) / remainder
            return Path(full_path)
    p = Path(folder)
    if p.is_absolute():
        return p
    return Path.home() / folder
