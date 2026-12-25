import os
from pathlib import Path

import certifi
from dotenv import load_dotenv

# Python from python.org comes without root certificates, so torch.hub could not download its models.
os.environ.setdefault("SSL_CERT_FILE", certifi.where())
load_dotenv(Path(__file__).resolve().parent.parent / ".env")  # what the host has already set wins
