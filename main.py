from __future__ import annotations

import tkinter as tk

from app import ImageViewerApp


def main() -> None:
    root = tk.Tk()
    ImageViewerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
