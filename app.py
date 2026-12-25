import json
import os
from pathlib import Path
import queue
import stat
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from tkinterdnd2 import COPY, DND_FILES, REFUSE_DROP, TkinterDnD

from pdf_sandbox import run_pdf_worker, sandbox_ready


APP_NAME = "PDF Password Remover"
PDF_TYPES = [("PDF documents", "*.pdf *.PDF"), ("All files", "*")]
EXPORT_SCRIPT = Path(__file__).with_name("pdf_export.py")
LEGACY_EXPORT_SCRIPT = Path(__file__).with_name("pdf_export.js")
PRINT_SCRIPT = Path(__file__).with_name("pdf_print.js")
MESSAGES = {
    "already-open": "This PDF is already unencrypted.",
    "wrong-password": "The password did not open this PDF. Check it and try again.",
    "owner-password-required": "The password opened the PDF. An unencrypted copy requires the owner password.",
    "existing-destination": "A file with this name already exists. Choose a different name for the copy.",
    "source-changed": "The PDF changed during processing. Select the file again and retry.",
    "write-error": "Could not save the copy. Choose a writable local folder that supports hard links.",
    "invalid-input": "Could not read or process this PDF. Check the file and try again.",
    "processing-timeout": "PDF processing timed out before a copy could be saved.",
}


def open_pdf(path):
    def open_without_waiting(name, flags):
        return os.open(name, flags | os.O_NONBLOCK)

    document = open(path, "rb", opener=open_without_waiting)
    try:
        if not stat.S_ISREG(os.fstat(document.fileno()).st_mode):
            raise OSError("Expected a regular file")
    except OSError:
        document.close()
        raise
    return document


def file_version(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def export_pdf(source, destination, password, *, print_copy=False, expected_version=None):
    if os.path.lexists(destination):
        return "existing-destination"

    try:
        original = open_pdf(source)
    except OSError:
        return "source-changed" if print_copy and expected_version is not None else "invalid-input"

    try:
        with original, TemporaryDirectory(prefix=".pdf-password-", dir=destination.parent) as temporary_directory:
            source_version = file_version(os.fstat(original.fileno()))
            if expected_version is not None and source_version != expected_version:
                return "source-changed"

            temporary_pdf = Path(temporary_directory) / "export.pdf"
            password_input = (json.dumps(password, ensure_ascii=False) + "\n").encode("utf-8")

            if print_copy:
                status = run_pdf_worker(PRINT_SCRIPT, original, temporary_pdf, password_input)
            else:
                status = run_pdf_worker(EXPORT_SCRIPT, original, temporary_pdf, password_input)
                # Older PDFs can encode the same typed password differently.
                if status == "wrong-password":
                    status = run_pdf_worker(LEGACY_EXPORT_SCRIPT, original, temporary_pdf, password_input)

            if file_version(os.fstat(original.fileno())) != source_version:
                return "source-changed"
            if status == "saved":
                output_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                with os.fdopen(os.open(temporary_pdf, output_flags), "rb") as copy:
                    if not stat.S_ISREG(os.fstat(copy.fileno()).st_mode) or copy.read(5) != b"%PDF-":
                        return "invalid-input"
                    os.fchmod(copy.fileno(), 0o600)
                # Publish the complete copy without replacing a file created in the meantime.
                os.link(temporary_pdf, destination, follow_symlinks=False)
            elif status not in MESSAGES and status != "print-copy-available":
                return "invalid-input"
            return status
    except FileExistsError:
        return "existing-destination"
    except subprocess.TimeoutExpired:
        return "processing-timeout"
    except OSError:
        return "write-error"


class PdfApp:
    def __init__(self, root):
        self.root = root
        self.source = tk.StringVar(root)
        self.status = tk.StringVar(root)
        self.results = queue.Queue()
        self.close_after_export = False
        root.title(APP_NAME)
        root.minsize(540, 320)

        content = ttk.Frame(root, padding=(24, 20))
        content.pack(fill="both", expand=True)
        content.columnconfigure(0, weight=1)
        ttk.Label(content, text=APP_NAME, font=("Sans", 17, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 16)
        )
        ttk.Label(
            content, text="Drag and drop a PDF here", anchor="center", padding=(12, 14), relief="groove"
        ).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 14))
        ttk.Label(content, text="PDF file").grid(row=2, column=0, sticky="w")
        ttk.Entry(content, textvariable=self.source, state="readonly").grid(
            row=3, column=0, sticky="ew", pady=(4, 12)
        )
        self.choose_button = ttk.Button(content, text="Choose file…", command=self.choose_pdf)
        self.choose_button.grid(row=3, column=1, padx=(8, 0), pady=(4, 12), sticky="e")

        ttk.Label(content, text="Current password").grid(row=4, column=0, sticky="w")
        self.password = ttk.Entry(content, show="•", exportselection=False)
        self.password.grid(row=5, column=0, columnspan=2, pady=(4, 14), sticky="ew")
        self.password.bind("<Return>", lambda _event: self.save_button.invoke())

        ttk.Label(content, textvariable=self.status, wraplength=460).grid(
            row=7, column=0, columnspan=2, sticky="w", pady=(10, 0)
        )
        self.save_button = ttk.Button(content, text="Save unencrypted copy…", command=self.save_pdf)
        self.save_button.grid(row=6, column=0, columnspan=2, sticky="e")
        self.save_button.state(["disabled"])
        self.choose_button.focus_set()

        root.drop_target_register(DND_FILES)
        root.dnd_bind("<<DropEnter>>", self.drop_action)
        root.dnd_bind("<<Drop>>", self.drop_pdf)

    def choose_pdf(self):
        selection = filedialog.askopenfilename(parent=self.root, title="Choose a PDF file", filetypes=PDF_TYPES)
        if selection:
            self.select_pdf(selection)

    def select_pdf(self, path):
        self.source.set(path)
        self.status.set("")
        self.password.delete(0, "end")
        self.password.focus_set()
        self.save_button.state(["!disabled"])

    def drop_action(self, _event):
        if self.choose_button.instate(["disabled"]) or self.root.grab_current() is not None:
            return REFUSE_DROP
        return COPY

    def drop_pdf(self, event):
        if self.drop_action(event) == REFUSE_DROP:
            return REFUSE_DROP

        paths = self.root.tk.splitlist(event.data)
        if len(paths) != 1:
            self.status.set("Drop one PDF at a time.")
            return REFUSE_DROP

        path = Path(paths[0])
        try:
            with open_pdf(path) as document:
                is_pdf = b"%PDF-" in document.read(1024)
        except OSError:
            is_pdf = False
        if not is_pdf:
            self.status.set("Drop a readable PDF file.")
            return REFUSE_DROP

        self.select_pdf(str(path))
        return COPY

    def save_pdf(self):
        password = self.password.get()
        if not password or "\x00" in password:
            self.status.set("Enter the current PDF password.")
            self.password.focus_set()
            return

        source = Path(self.source.get())
        selection = filedialog.asksaveasfilename(
            parent=self.root,
            title="Save the unencrypted PDF copy",
            initialdir=source.parent,
            initialfile=f"{source.stem}-unlocked.pdf",
            defaultextension=".pdf",
            filetypes=PDF_TYPES,
            confirmoverwrite=False,
        )
        if not selection:
            return

        self.password.delete(0, "end")
        self.start_export(source, Path(selection), password)

    def start_export(self, source, destination, password, *, print_copy=False, expected_version=None):
        for control in (self.choose_button, self.password, self.save_button):
            control.state(["disabled"])
        self.status.set("Preparing the print copy…" if print_copy else "Processing the PDF…")
        self.root.protocol("WM_DELETE_WINDOW", self.wait_to_close)

        def run_export():
            try:
                version = expected_version if print_copy else file_version(source.stat())
            except OSError:
                self.results.put(("invalid-input", None))
                return
            status = export_pdf(source, destination, password, print_copy=print_copy, expected_version=version)
            self.results.put((status, version))

        Thread(target=run_export, daemon=True).start()
        self.root.after(60, self.show_result, source, destination, password)

    def wait_to_close(self):
        self.close_after_export = True
        self.status.set("Waiting for the save to finish…")

    def show_result(self, source, destination, password):
        try:
            status, source_version = self.results.get_nowait()
        except queue.Empty:
            self.root.after(60, self.show_result, source, destination, password)
            return

        if self.close_after_export:
            self.root.destroy()
            return

        self.root.protocol("WM_DELETE_WINDOW", self.root.destroy)
        for control in (self.choose_button, self.password, self.save_button):
            control.state(["!disabled"])

        if status == "saved":
            self.status.set(f"Saved to {destination}")
        elif status == "print-copy-available":
            self.status.set("The password opened the PDF. This document allows printing.")
            if messagebox.askyesno(
                "Unencrypted print copy",
                "The password opened the PDF. This document allows printing. "
                "Save the printed page images as an unencrypted PDF?",
                parent=self.root,
                default="no",
            ):
                self.start_export(source, destination, password, print_copy=True, expected_version=source_version)
            else:
                self.status.set("Print copy canceled.")
                self.password.focus_set()
        else:
            self.status.set(MESSAGES[status])
            messagebox.showinfo(APP_NAME, MESSAGES[status], parent=self.root)
            self.password.focus_set()


if __name__ == "__main__":
    window = TkinterDnD.Tk()
    window.tk.call("::msgcat::mclocale", "en")
    if sandbox_ready():
        PdfApp(window)
        window.mainloop()
    else:
        window.withdraw()
        messagebox.showerror(APP_NAME, "Could not start the isolated PDF worker. Check the installation requirements.", parent=window)
        window.destroy()
