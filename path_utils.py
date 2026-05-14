from __future__ import annotations

import os
from pathlib import Path
import tkinter as tk
import tkinter.font as tkfont


def shorten_path_to_fit(text: str | None, button: tk.Button, prefix: str = "") -> str:
    if not text:
        return prefix + "не выбрана"

    full_text = f"{prefix}{text}"

    button.update_idletasks()
    available_width = button.winfo_width()

    if available_width <= 1:
        return full_text

    font = tkfont.nametofont(button.cget("font"))
    max_width = max(20, available_width - 20)

    if font.measure(full_text) <= max_width:
        return full_text

    path = str(text)
    parts = Path(path).parts

    if len(parts) <= 2:
        trimmed = "..." + path[-max(1, len(path) // 2):]
        candidate = f"{prefix}{trimmed}"
        while len(trimmed) > 4 and font.measure(candidate) > max_width:
            trimmed = "..." + trimmed[4:]
            candidate = f"{prefix}{trimmed}"
        return candidate

    start = parts[0]
    end_parts = list(parts[1:])

    for take_last in range(min(len(end_parts), 3), 0, -1):
        tail = end_parts[-take_last:]
        shortened_path = os.path.join(start, "...", *tail)
        candidate = f"{prefix}{shortened_path}"
        if font.measure(candidate) <= max_width:
            return candidate

    tail_text = path
    candidate = f"{prefix}{tail_text}"
    while len(tail_text) > 4 and font.measure(candidate) > max_width:
        tail_text = "..." + tail_text[4:]
        candidate = f"{prefix}{tail_text}"

    return candidate
