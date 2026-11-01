"""Safe local file operations for JARVIS."""

from pathlib import Path


def _get_safe_path(file_path, allowed_directory):
    base = Path(allowed_directory).resolve()
    target = (base / file_path).resolve()

    if target != base and base not in target.parents:
        raise ValueError("Access outside the allowed directory is blocked.")

    return target


def list_files(directory, allowed_directory):
    try:
        target = _get_safe_path(directory, allowed_directory)

        if not target.is_dir():
            return {"success": False, "message": "Directory not found."}

        files = [
            {
                "name": item.name,
                "type": "folder" if item.is_dir() else "file"
            }
            for item in target.iterdir()
        ]

        return {"success": True, "files": files}

    except (OSError, ValueError):
        return {"success": False, "message": "Unable to list files."}


def read_file(file_path, allowed_directory):
    try:
        target = _get_safe_path(file_path, allowed_directory)

        if not target.is_file():
            return {"success": False, "message": "File not found."}

        if target.stat().st_size > 1_000_000:
            return {"success": False, "message": "File is too large."}

        content = target.read_text(encoding="utf-8")

        return {
            "success": True,
            "file": target.name,
            "content": content
        }

    except UnicodeDecodeError:
        return {"success": False, "message": "Unsupported file encoding."}

    except (OSError, ValueError):
        return {"success": False, "message": "Unable to read file."}
