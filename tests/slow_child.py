"""A deliberately slow PDF parse for tests/test_wo9.py. It lives in its own small module because the PDF
child imports it by name, and importing the whole test module there would take longer than the parse."""
import time

from hub import ingest


def slow_grid(data):
    time.sleep(3)
    return ingest.pdf_grid_json(data)


def sleep_long(_data):
    time.sleep(30)
    return "late"


def env_names(_data):
    import json
    import os
    return json.dumps(sorted(os.environ))
