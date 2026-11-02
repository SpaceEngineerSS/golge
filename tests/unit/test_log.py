import logging
from pathlib import Path

from golge.log import configure


def test_file_handler_receives_utc_records(tmp_path: Path) -> None:
    log_file = tmp_path / "logs" / "run.log"
    try:
        configure(logging.INFO, log_file)
        logging.getLogger("golge.test").info("hello")
        for handler in logging.getLogger().handlers:
            handler.flush()
        text = log_file.read_text(encoding="utf-8")
    finally:
        for handler in logging.getLogger().handlers:
            handler.close()
        logging.getLogger().handlers.clear()
    assert "golge.test: hello" in text
    assert "Z INFO" in text
