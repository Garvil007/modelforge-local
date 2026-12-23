"""GET /system — hardware/environment info the frontend's "Local Agent" panel shows
once paired (CPU, RAM, GPU/CUDA, disk, OS). See docs/ARCHITECTURE.md's "Discovery" row.
"""

from __future__ import annotations

import platform
import shutil
from typing import Any

import psutil
from fastapi import APIRouter

router = APIRouter(prefix="/system", tags=["system"])


def _gpu_info() -> list[dict[str, Any]]:
    try:
        import torch

        if not torch.cuda.is_available():
            return []
        return [
            {
                "name": torch.cuda.get_device_name(index),
                "memoryTotalBytes": torch.cuda.get_device_properties(index).total_memory,
                "backend": "cuda",
            }
            for index in range(torch.cuda.device_count())
        ]
    except ImportError:
        return []


@router.get("")
def get_system_info() -> dict[str, Any]:
    disk = shutil.disk_usage("/")
    return {
        "os": platform.system(),
        "osVersion": platform.version(),
        "architecture": platform.machine(),
        "cpu": {
            "name": platform.processor() or platform.machine(),
            "logicalCores": psutil.cpu_count(logical=True),
            "physicalCores": psutil.cpu_count(logical=False),
        },
        "ramTotalBytes": psutil.virtual_memory().total,
        "ramAvailableBytes": psutil.virtual_memory().available,
        "diskFreeBytes": disk.free,
        "gpus": _gpu_info(),
    }
