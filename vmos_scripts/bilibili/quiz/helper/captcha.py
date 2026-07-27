"""转正答题任务中的验证码页面处理。"""

from __future__ import annotations

import json
import logging

from common_helper.image_ocr import OcrLine


def handle_captcha(
    trigger: str,
    screen_text: str,
    lines: list[OcrLine],
    screen_width: int,
    screen_height: int,
) -> None:
    """记录验证码上下文。

    当前不自动识别或点击验证码，避免误操作。后续实现验证码能力时，应继续
    保持此函数为 quiz 任务内部封装，由任务入口调用。
    """
    raw_ocr = {
        "screen": {"width": screen_width, "height": screen_height},
        "fullText": screen_text,
        "lines": [line.as_dict() for line in lines],
    }
    logging.warning("检测到验证码提示：%s", trigger)
    logging.warning(
        "触发验证码安全跳过：ocr_lines=%d；当前版本不执行识别或点击",
        len(lines),
    )
    logging.debug(
        "验证码 OCR：%s",
        json.dumps(raw_ocr, ensure_ascii=False),
    )
