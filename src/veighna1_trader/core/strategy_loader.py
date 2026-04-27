from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path
from types import ModuleType
from typing import Type

from loguru import logger
from vnpy_ctastrategy import CtaTemplate


def load_strategy_class_from_local_folder(class_name: str, folder: str | Path = "strategies") -> Type[CtaTemplate]:
    """
    从项目根目录 ./strategies 扫描加载策略类（与 vnpy_ctastrategy 的加载约定一致），
    用于回测与离线工具中直接定位策略类。
    """
    folder_path = Path(folder)
    if not folder_path.exists():
        raise FileNotFoundError(f"strategy folder not found: {folder_path.resolve()}")

    # Ensure folder is importable as a package (has __init__.py)
    init_py = folder_path / "__init__.py"
    if not init_py.exists():
        init_py.write_text("", encoding="utf-8")

    pkg_name = folder_path.name

    for modinfo in pkgutil.iter_modules([str(folder_path)]):
        if modinfo.name.startswith("_"):
            continue
        module_name = f"{pkg_name}.{modinfo.name}"
        try:
            mod: ModuleType = importlib.import_module(module_name)
            importlib.reload(mod)
        except Exception:
            logger.exception("failed to import strategy module {}", module_name)
            continue

        if hasattr(mod, class_name):
            cls = getattr(mod, class_name)
            if isinstance(cls, type) and issubclass(cls, CtaTemplate):
                return cls

    raise LookupError(f"strategy class not found in {folder_path}: {class_name}")

