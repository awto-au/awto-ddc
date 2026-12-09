#!/usr/bin/env python3
"""The awto OSD screen sources in fw/osd (console, cards, selector): one list for host tools that read their #defines and tables.

usage (library): con_src.text(root) -> console.h first, then every .c (first #define wins for readers that take the first)
"""
from pathlib import Path

HEADER = "fw/osd/console.h"
FILES = (HEADER, "fw/osd/con_text.c", "fw/osd/console.c", "fw/osd/con_panels.c", "fw/osd/console_log.c", "fw/osd/log_fmt.c",
         "fw/osd/osd_cards.c", "fw/osd/info_card.c", "fw/osd/selector.c", "fw/osd/console_txt.c", "fw/osd/gpio_txt.c")


def text(root) -> str:
    """the sources of a tree, joined (a file a tree does not have is skipped)"""
    return "\n".join((Path(root) / f).read_text() for f in FILES if (Path(root) / f).is_file())
