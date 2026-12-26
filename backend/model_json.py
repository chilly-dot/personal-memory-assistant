import json
import re


def parse_json(text):
    text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.I).strip()
    try:
        return json.loads(text)
    except ValueError:
        match = re.search(r"\{[\s\S]*\}", text)
        if match:
            return json.loads(match[0])
        raise ValueError("模型输出不是 JSON")


