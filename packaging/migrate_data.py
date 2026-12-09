"""把源码版数据复制到安装版用户目录；默认只预览，不删除源数据。"""
from __future__ import annotations

import argparse
import shutil
from datetime import datetime
from pathlib import Path


FILES = ("settings.json", "todos.json", "index.json", "vectors.npy")


def migrate(source: Path, target: Path, apply: bool) -> list[str]:
    source = source.resolve()
    target = target.resolve()
    if source == target or source in target.parents or target in source.parents:
        raise ValueError("源目录和目标目录不能相同或互相包含")
    if not source.is_dir():
        raise FileNotFoundError(source)
    inputs = [source / name for name in FILES]
    inputs.extend(source.glob("memories.*.jsonl"))
    inputs = [path for path in inputs if path.is_file()]
    if (source / "attachments").is_dir():
        inputs.extend(path for path in (source / "attachments").rglob("*") if path.is_file())
    if not inputs:
        raise ValueError("源目录没有可迁移的数据")
    existing = target.exists() and any(target.iterdir())
    backup = target.parent / (target.name + "-backup-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    if apply:
        target.parent.mkdir(parents=True, exist_ok=True)
        if existing:
            shutil.copytree(target, backup)
        target.mkdir(parents=True, exist_ok=True)
        for path in inputs:
            dest = target / path.relative_to(source)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
    return [f"源目录：{source}", f"目标目录：{target}", f"文件数量：{len(inputs)}",
            f"目标原有数据备份：{backup if existing else '无'}",
            "状态：已复制，源数据未删除" if apply else "状态：仅预览，添加 --apply 执行复制"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1] / "backend" / "data")
    parser.add_argument("--target", type=Path, default=Path.home() / "AppData" / "Local" / "PersonalMemory" / "data")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print("\n".join(migrate(args.source, args.target, args.apply)))
