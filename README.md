# PDF Password Remover

An offline Linux desktop app for saving unencrypted copies of PDFs using the current password. Supports drag and drop and image-based print copies when the document allows printing.

## Run

In the repository directory on Zorin OS 18 or Ubuntu 24.04, run these commands.

```bash
sudo apt install python3-tk python3-venv libqpdf29t64 mupdf-tools bubblewrap
python3 -m venv .venv
.venv/bin/python -m pip install --require-hashes --only-binary=:all: -r requirements.txt
.venv/bin/python app.py
```

Drop a PDF into the app, enter its password, and save the copy to a local folder that supports hard links. PDF workers run without network access. Keep your system packages updated to receive PDF engine security fixes.
