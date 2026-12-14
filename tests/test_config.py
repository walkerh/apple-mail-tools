"""Reading config.toml."""

import pytest

from apple_mail_tools import MailError
from apple_mail_tools.config import Config, load_config


def test_missing_file_means_defaults(config_file):
    assert load_config() == Config()


def test_hide_subjects(config_file):
    config_file.write_text('hide_subjects = ["[secure]", "[encrypt]"]\n')
    assert load_config().hide_subjects == ("[secure]", "[encrypt]")


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("hide_subjects = [", "Cannot read"),
        ('hide_subject = ["[secure]"]', "unknown setting hide_subject"),
        ('hide_subjects = "[secure]"', "must be a list"),
        ('hide_subjects = ["[secure]", " "]', "must be a list"),
        ('hide_subjects = ["[secure] "]', "without leading or trailing"),
        ("hide_subjects = [1]", "must be a list"),
    ],
)
def test_unusable_config_is_an_error(config_file, text, problem):
    config_file.write_text(text + "\n")
    with pytest.raises(MailError, match=problem):
        load_config()


def test_invalid_utf8_is_an_error(config_file):
    config_file.write_bytes(b'hide_subjects = ["\xff"]\n')
    with pytest.raises(MailError, match="Cannot read"):
        load_config()
