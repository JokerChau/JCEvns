"""JSON 配置文件读写。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Mapping

from .errors import JcevnsError
from .languages import get_language
from .models import Kit
from .paths import config_file

SCHEMA_VERSION = 2


class ConfigStore:
    """负责加载 / 原子保存 kit 配置。

    配置结构（version 2，按语言分组；同名 kit 可以出现在不同语言下）：
        {
          "version": 2,
          "kits": {
            "c": {
              "myCEnv": {"compiler": "...", "constructor": "...", ...}
            },
            "cpp": {
              "myCEnv": {"compiler": "...", "constructor": "...", ...}
            }
          }
        }

    version 1 的旧配置不兼容，读取时会直接报版本不支持。
    """

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path is not None else config_file()

    def load(self) -> dict[str, dict[str, Kit]]:
        try:
            text = self.path.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            return {}
        except OSError as exc:
            raise JcevnsError(f"读取配置文件失败：{self.path}（{exc}）") from exc

        if not text.strip():
            raise JcevnsError(f"配置文件为空或损坏：{self.path}")

        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise JcevnsError(
                f"配置文件不是合法的 JSON：{self.path}（{exc.msg}，第 {exc.lineno} 行）"
            ) from exc

        if not isinstance(data, dict):
            raise JcevnsError(f"配置文件格式不正确：{self.path}")
        if data.get("version") != SCHEMA_VERSION:
            raise JcevnsError(
                f"不支持的配置文件版本：{data.get('version')!r}"
                f"（本版本只支持 {SCHEMA_VERSION}；旧版配置不兼容，请重新添加 kit）"
            )

        raw_kits = data.get("kits", {})
        if not isinstance(raw_kits, dict):
            raise JcevnsError(f"配置文件中 kits 字段必须是 JSON 对象：{self.path}")

        kits: dict[str, dict[str, Kit]] = {}
        for raw_language, raw_language_kits in raw_kits.items():
            if not isinstance(raw_language, str):
                raise JcevnsError(f"配置文件中存在非法的语言键：{raw_language!r}")
            language = get_language(raw_language)
            if language is None or not language.implemented:
                raise JcevnsError(f"配置文件中存在无法识别的语言：{raw_language}")
            if not isinstance(raw_language_kits, dict):
                raise JcevnsError(
                    f"配置文件中语言 “{language.display_name}” 的内容必须是 JSON 对象"
                )
            inner: dict[str, Kit] = {}
            for name, raw in raw_language_kits.items():
                if not isinstance(name, str):
                    raise JcevnsError(f"配置文件中存在非法的 kit 名称：{name!r}")
                inner[name] = Kit.from_dict(name, language.code, raw)
            kits[language.code] = inner
        return kits

    def save(self, kits: Mapping[str, Mapping[str, Kit]]) -> None:
        data = {
            "version": SCHEMA_VERSION,
            "kits": {
                language: {
                    name: kit.to_dict() for name, kit in inner.items()
                }
                for language, inner in kits.items()
                if inner
            },
        }
        text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"

        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise JcevnsError(f"创建配置目录失败：{self.path.parent}（{exc}）") from exc

        # 先写同目录临时文件，再替换目标文件，避免写到一半留下损坏的 JSON。
        temp_path = self.path.with_name(f"{self.path.name}.tmp-{os.getpid()}")
        try:
            temp_path.write_text(text, encoding="utf-8")
            os.replace(temp_path, self.path)
        except OSError as exc:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise JcevnsError(f"写入配置文件失败：{self.path}（{exc}）") from exc
