"""Download helper: urllib first, then the system `curl` (handles Macs whose
Python is missing SSL certificates)."""
import subprocess
import urllib.request

UA = "BADbandit/0.2 (humanitarian early-warning map)"


def get(url, data=None, timeout=180):
    try:
        req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except Exception as e:
        cmd = ["curl", "-sSfL", "--max-time", str(timeout), "-A", UA, url]
        if data is not None:
            cmd[1:1] = ["--data-binary", "@-"]
        try:
            return subprocess.run(cmd, input=data, capture_output=True, check=True).stdout
        except Exception:
            raise RuntimeError(f"could not download {url}: {e}")
