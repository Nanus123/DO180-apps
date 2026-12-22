"""GPU detection. PyTorch is optional; everything also runs on the CPU with NumPy."""
try:
    import torch
except ImportError:                                  # image built without GPU support
    torch = None


def info() -> dict:
    if torch is None:
        return {"backend": "numpy", "gpu": None, "note": "Built without PyTorch; ML runs on the CPU."}
    if torch.cuda.is_available():
        return {"backend": "torch-cuda", "gpu": torch.cuda.get_device_name(0),
                "vram_gb": round(torch.cuda.get_device_properties(0).total_memory / 1e9, 1)}
    return {"backend": "torch-cpu", "gpu": None, "note": "PyTorch found but no NVIDIA GPU is visible."}


def cuda() -> bool:
    return torch is not None and torch.cuda.is_available()
