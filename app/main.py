import argparse
import json
from pathlib import Path
import tkinter as tk
from app.window import Window

def main():
    parser = argparse.ArgumentParser(description='OCCAM Visual Builder')
    parser.add_argument('project', nargs='?')
    parser.add_argument('--smoke-report', help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = tk.Tk()
    window = Window(root, args.project)
    if args.smoke_report:
        def verify_launch():
            Path(args.smoke_report).write_text(json.dumps({
                'mapped': bool(root.winfo_ismapped()), 'title': root.title(),
                'tk_version': root.tk.call('info', 'patchlevel'),
                'project': str(window.project.path) if window.project else None,
                'files': list(window.files.get_children()),
                'source_loaded': window.editor.value() if window.project else None,
                'worker_active': bool(window.controller and window.controller.busy)
            }, indent=2) + '\n')
            root.destroy()
        root.after(500, verify_launch)
    root.mainloop()

if __name__ == '__main__': main()
