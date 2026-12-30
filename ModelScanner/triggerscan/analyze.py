"""Turn a scan's raw scores into one ranking."""
import numpy as np


def standardize(x):
    """Centre and scale a score (on a log scale) by median and spread."""
    x = np.log(np.asarray(x, dtype=np.float64) + 1e-12)
    mid = np.median(x)
    return (x - mid) / (np.percentile(x, 75) - np.percentile(x, 25) + 1e-9)


def against_others(scans, name, method):
    """How unusual a word's reaction is compared with the other LoRAs."""
    others = np.stack([standardize(s["scores"][method]) for n, s in scans.items()
                       if n != name and method in s["scores"]])
    mine = standardize(scans[name]["scores"][method])
    spread = others.std(0)
    return (mine - others.mean(0)) / np.sqrt(spread ** 2 + np.median(spread) ** 2)


def compared(scans, name):
    """Ranking for one LoRA against the comparison LoRAs ("ref:mean4" in REPORT.md)."""
    methods = [m for m in ("te_shift_end", "unet_tokenscanner", "unet_svd_end", "full_end")
               if m in scans[name]["scores"]]
    return np.mean([against_others(scans, name, m) for m in methods], axis=0)


def alone(scan):
    """Ranking with nothing to compare against; flat scores (no such part) are left out."""
    return np.mean([standardize(s) for s in scan["scores"].values() if max(s) - min(s) > 1e-6], axis=0)
