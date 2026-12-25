import ctypes
import json
from pathlib import Path
import sys


def export_authorized_copy(source, destination, password):
    if not password or "\x00" in password:
        return "wrong-password"

    qpdf = ctypes.CDLL("libqpdf.so.29")
    qpdf.qpdfjob_run_from_argv.argtypes = [ctypes.POINTER(ctypes.c_char_p)]
    qpdf.qpdfjob_run_from_argv.restype = ctypes.c_int
    qpdf.qpdflogger_default_logger.argtypes = []
    qpdf.qpdflogger_default_logger.restype = ctypes.c_void_p
    qpdf.qpdflogger_set_save.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int
    ]
    qpdf.qpdflogger_set_save.restype = None
    qpdf.qpdflogger_cleanup.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
    qpdf.qpdflogger_cleanup.restype = None

    def run_job(*arguments):
        # This array is passed to the library in memory, never to the OS as command-line arguments.
        values = [b"qpdf", *(argument.encode("utf-8") for argument in arguments), None]
        return qpdf.qpdfjob_run_from_argv((ctypes.c_char_p * len(values))(*values))

    output = bytearray()
    logger = ctypes.c_void_p(qpdf.qpdflogger_default_logger())

    @ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p)
    def capture_json(data, length, _context):
        output.extend(ctypes.string_at(data, length))
        return 0

    with Path(source).open("rb") as original:
        # Inspect and export the same open document even if its original name is replaced.
        input_path = f"/proc/self/fd/{original.fileno()}"
        password_option = f"--password={password}"
        try:
            log_to_callback = 4
            qpdf.qpdflogger_set_save(logger, log_to_callback, capture_json, None, 0)
            inspected = run_job("--json", "--json-key=encrypt", password_option, input_path)
        finally:
            log_to_default = 0
            qpdf.qpdflogger_set_save(logger, log_to_default, None, None, 0)
            qpdf.qpdflogger_cleanup(ctypes.byref(logger))

        if inspected not in (0, 3):
            if run_job("--requires-password", password_option, input_path) == 0:
                return "wrong-password"
            return "invalid-input"

        encryption = json.loads(output)["encrypt"]
        if not encryption["encrypted"]:
            return "already-open"
        if not encryption["ownerpasswordmatched"]:
            if not encryption["userpasswordmatched"]:
                return "wrong-password"
            if not all(encryption["capabilities"].values()):
                if encryption["capabilities"]["printlow"]:
                    return "print-copy-available"
                return "owner-password-required"

        saved = run_job("--decrypt", password_option, input_path, destination)
        return "saved" if saved in (0, 3) and Path(destination).stat().st_size else "invalid-input"


if __name__ == "__main__":
    print(export_authorized_copy(sys.argv[1], sys.argv[2], json.load(sys.stdin)))
