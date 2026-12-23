#!/usr/bin/env python3
"""Sync a local folder with a MicroPython device filesystem over serial REPL.

Usage:
    python sync_mpfs.py [OPTIONS] [FOLDER]

Examples:
    python sync_mpfs.py                      # auto-detect mode, sync src/ to /dev/ttyACM0
    python sync_mpfs.py --diff src/          # show differences only
    python sync_mpfs.py --upload src/        # force upload (local -> device)
    python sync_mpfs.py --download src/      # force download (device -> local)
    python sync_mpfs.py /path/to/code /dev/ttyUSB0

Modes:
    --upload     Local is authoritative. Uploads local files to device,
                 deletes files on device not present locally.

    --download   Device is authoritative. Downloads device files to local,
                 deletes local files not present on device.

    (default)    Auto-detect: if FOLDER is empty, uses --download;
                 otherwise uses --upload.

Sync behavior:
    File present               --upload mode                      --download mode
    locally but not on device: Uploaded to device.              Deleted from local.
    On device but not locally: Deleted from device.             Downloaded to local.
    Present in both locations:  Uploaded (overwrites if diff).   Downloaded (overwrites if diff).

    --diff:  Only lists differences, does not modify anything.
"""

import argparse
import binascii
import hashlib
import os
import re
import sys
import time

try:
    import serial
except ImportError:
    print("Error: pyserial is required. Install with: pip install pyserial", file=sys.stderr)
    sys.exit(1)

# Serial constants
CTRLC_DELAY = 0.15
PROMPT_RE = re.compile(rb'>>>|Traceback')

# Files that live on the device and must not be uploaded/deleted by a code
# sync (credentials and configuration created through the setup page).
DEVICE_MANAGED = {
    'config.json',
    'config.json.tmp',
    'wificredentials.py',
}


class _Timer:
    """Simple timer that records elapsed time for a named block."""
    def __init__(self, show=False):
        self._start = time.time()
        self._last = self._start
        self._blocks = []
        self._show = show

    def start(self, name):
        self._name = name
        self._last = self._start

    def lap(self, name):
        now = time.time()
        delta = now - self._last
        total = now - self._start
        self._blocks.append((name, delta, total))
        self._last = now

    def stop(self):
        self.lap('total')
        total = self._blocks[-1][2]
        if self._show:
            print("\n--- Timing (total {:.2f}s) ---".format(total))
            for name, delta, elapsed in self._blocks:
                print("  {:30s} {:6.2f}s  ({:.2f}s total)".format(name, delta, elapsed))
            print("---")
        return self._blocks


# Global timer instance
_timer = None


def timer_start(show=False):
    global _timer
    _timer = _Timer(show=show)


def timer_lap(name):
    global _timer
    if _timer:
        _timer.lap(name)


def timer_stop():
    global _timer
    if _timer:
        return _timer.stop()
    return None


# ---------------------------------------------------------------------------
# Serial helpers
# ---------------------------------------------------------------------------




def check_device_capabilities(ser):
    """Check that the device has required modules and hashing capability."""
    # Check os.listdir availability (required for file listing)
    cmd = "import os;print('listdir-ok',len(os.listdir('/')))"
    success, output = send_cmd(ser, cmd, timeout=5)
    if not success:
        print("  ! os.listdir failed - device not supported")
        return False
    print("  os.listdir: OK")

    # Try hashlib.sha256
    cmd = "import hashlib,binascii;print('sha256',binascii.hexlify(hashlib.sha256(b'test').digest()).decode())"
    success, output = send_cmd(ser, cmd, timeout=5)
    if success and 'sha256' in output.lower():
        print("  Hash: hashlib.sha256")
        return True

    print("  ! All hash methods failed")
    return False


def send_ctrl_c(ser):
    """Send Ctrl+C to interrupt/recover REPL."""
    ser.write(b'\x03')
    time.sleep(CTRLC_DELAY)


def recover_repl(ser, timeout=5):
    """Send Ctrl+C twice and wait for REPL prompt."""
    send_ctrl_c(ser)
    send_ctrl_c(ser)
    _wait_prompt(ser, timeout)


def _wait_prompt(ser, timeout=3):
    """Wait until the REPL shows >>> prompt."""
    deadline = time.time() + timeout
    ser.reset_input_buffer()
    idle_start = None
    idle_threshold = 0.2
    while time.time() < deadline:
        if ser.in_waiting:
            data = ser.read(ser.in_waiting)
            if PROMPT_RE.search(data):
                time.sleep(0.05)
                return True
            idle_start = None
        else:
            if idle_start is None:
                idle_start = time.time()
            elif time.time() - idle_start >= idle_threshold:
                break
        time.sleep(0.001)
    return False


def send_cmd(ser, cmd, timeout=5, sentinel=None):
    """Send a single-line command and return the output.

    Reads until the REPL prompt ``>>>`` shows up, indicating the command has
    finished.  Falls back to timeout if the prompt is not detected.

    When ``sentinel`` (raw bytes/str expected in the output) is given, reading
    continues until that marker appears instead of giving up on a short pause.
    This matters for commands that do work in bursts (e.g. hashing a large
    file): the 0.1s idle fallback below would otherwise cut the output short
    and make existing files look "missing".

    Returns (success: bool, output: str).
    """
    # Drain anything pending (e.g. a leftover prompt) before sending.
    try:
        ser.reset_input_buffer()
    except Exception:
        pass
    ser.write((cmd + '\n').encode())
    output = b''
    sentinel_b = sentinel.encode() if isinstance(sentinel, str) else sentinel
    idle_start = None
    idle_threshold = 0.1
    deadline = time.time() + timeout
    while time.time() < deadline:
        if ser.in_waiting:
            chunk = ser.read(ser.in_waiting)
            output += chunk
            if sentinel_b is not None:
                # Wait specifically for the end marker: a leftover prompt or a
                # pause must not be mistaken for completion.
                if sentinel_b in output:
                    break
            elif b'>>> ' in output or b'>>>\r\n' in output:
                break
            idle_start = None
        else:
            # Only fall back to the idle heuristic when no sentinel is expected.
            if sentinel_b is None:
                if idle_start is None:
                    idle_start = time.time()
                elif time.time() - idle_start >= idle_threshold:
                    break
        time.sleep(0.001)

    # Check for errors
    text = output.decode('utf-8', errors='replace')
    if 'Traceback' in text:
        return False, text
    # Return everything between the command echo and the final prompt
    lines = text.split('\r\n')
    result_lines = []
    skip = True
    for line in lines:
        if skip:
            # Skip the command echo line
            if line.strip() == cmd.strip() or line.startswith(cmd.strip()):
                skip = False
                continue
            # If first line doesn't match, include everything
            if result_lines == []:
                skip = False
        if line.strip():
            result_lines.append(line)
    return True, '\n'.join(result_lines).strip()


# ---------------------------------------------------------------------------
# Filesystem listing (tree) — values are now hashes (or None for dirs)
# ---------------------------------------------------------------------------

def _parse_device_listing(output):
    entries = []
    for line in output.split('\n'):
        line = line.strip()
        if not line or line.startswith('[') or line.startswith('>') or line.startswith('T'):
            continue
        parts = line.split(' ')
        if len(parts) >= 3:
            name = parts[0]
            try:
                hex_hash = parts[1]
                # sha256 hex digests are exactly 64 chars; this rejects the
                # echoed command line and the sentinel line.
                if len(hex_hash) != 64 or any(c not in '0123456789abcdef' for c in hex_hash.lower()):
                    continue
                is_dir = parts[2] == 'True'
                entries.append((name, hex_hash, is_dir))
            except (ValueError, IndexError):
                continue
    return entries


def _list_device_files_silent(ser, path='.'):
    """List files on the device. Returns list of (name, hash_hex, is_dir) tuples.

    Files are hashed in small chunks.  Reading a whole file (``open(f).read()``)
    needs more heap than the ESP32 has, so anything beyond a few KB raises
    MemoryError, truncating the listing and making every file look "missing"
    (causing a full re-upload on every sync).  The helper definition and the
    listing are sent as one command so the helper cannot be lost between REPL
    statements.
    """
    cmd = ("exec('def _sha(fp):\\n"
           " import hashlib\\n"
           " h=hashlib.sha256()\\n"
           " f=open(fp,\"rb\")\\n"
           " while True:\\n"
           "  b=f.read(256)\\n"
           "  if not b: break\\n"
           "  h.update(b)\\n"
           " f.close()\\n"
           " return h');"
           "import os,binascii;"
           "[print(f+' '+binascii.hexlify(_sha(f).digest()).decode()+' '+str(os.stat(f)[0]&0o170000==0o040000)) for f in os.listdir('%s')];"
           "print(chr(1)+'END'+chr(2))") % path

    for attempt in range(2):
        success, output = send_cmd(ser, cmd, timeout=60, sentinel="\x01END\x02")
        if success:
            entries = _parse_device_listing(output)
            if entries:
                return entries
        time.sleep(0.5)
    return []


def list_device_tree(ser, prefix=''):
    """Recursively list all files on the device.

    Returns dict mapping device_path -> hash_hex (str) or None (for dirs).
    """
    result = {}
    entries = _list_device_files_silent(ser, prefix or '.')

    for name, hex_hash, is_dir in entries:
        if name in DEVICE_MANAGED:
            continue
        full_path = "{}/{}".format(prefix, name) if prefix else name
        if is_dir:
            result[full_path] = None  # directory
            result.update(list_device_tree(ser, full_path))
        else:
            result[full_path] = hex_hash  # file with hash

    return result


# ---------------------------------------------------------------------------
# Local tree — values are now hashes
# ---------------------------------------------------------------------------

def _local_file_hash(filepath):
    """Compute SHA256 hash of a local file. Returns hex string."""
    try:
        h = hashlib.sha256()
        with open(filepath, 'rb') as f:
            while True:
                data = f.read(4096)
                if not data:
                    break
                h.update(data)
        return h.hexdigest()
    except OSError:
        return '00000000'


def list_local_tree(folder):
    """Recursively list all files in local folder.

    Returns dict mapping relative_path -> hash_hex (str).
    Skips hidden files/dirs and common non-source directories.
    """
    result = {}
    skip_dirs = {'.', '__pycache__', '.git', '.venv', 'venv', 'node_modules'}
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith('.') and d not in skip_dirs]
        for fname in sorted(files):
            if fname.startswith('.'):
                continue
            if fname in DEVICE_MANAGED:
                continue
            full = os.path.join(root, fname)
            rel = os.path.relpath(full, folder).replace(os.sep, '/')
            result[rel] = _local_file_hash(full)
    return result


# ---------------------------------------------------------------------------
# Remote file read (full content) — needed for actual transfers
# ---------------------------------------------------------------------------

def read_file_remote(ser, remote_path, progress_cb=None):
    """Read a file from the device as hex-encoded string.

    Returns (success, hex_string).
    """
    cmd = "h=binascii.hexlify(open('{}','rb').read()).decode();print(h)".format(remote_path)
    ser.write((cmd + '\n').encode())
    deadline = time.time() + 30
    output = b''
    while time.time() < deadline:
        chunk = ser.read(ser.in_waiting or 256)
        if chunk:
            output += chunk
            if PROMPT_RE.search(output):
                break
        time.sleep(0.02)

    text = output.decode('utf-8', errors='replace')
    if 'Traceback' in text:
        return False, ""

    # Find the hex output line
    hex_line = ""
    for line in output.split('\n'):
        line = line.strip()
        if len(line) > 10 and all(c in '0123456789abcdef' for c in line.lower()):
            hex_line = line
            break
    if not hex_line:
        return False, ""

    file_size = len(hex_line) // 2
    if progress_cb:
        progress_cb(file_size, file_size)

    return True, hex_line


def write_file_remote(ser, remote_path, content_bytes, progress_cb=None):
    """Write content to a file on the device using hex encoding.

    Sends in chunks to allow progress tracking.
    Returns True on success.
    """
    mkdirs_remote(ser, remote_path)

    hex_data = binascii.hexlify(content_bytes).decode('ascii')
    total_chunks = (len(hex_data) + 179) // 180
    chunk_size = 180

    # First chunk: open file and start writing
    chunk_idx = 0
    result = True

    # Build and send chunks sequentially with progress
    for i in range(0, len(hex_data), chunk_size):
        chunk_idx += 1
        chunk_hex = hex_data[i:i + chunk_size]

        if chunk_idx == 1:
            cmd = "f=open('{}','wb');f.write(binascii.unhexlify('{}'))".format(remote_path, chunk_hex)
        else:
            cmd = "f.write(binascii.unhexlify('{}'))".format(chunk_hex)

        if chunk_idx >= total_chunks:
            cmd += ";f.close()"

        success, output = send_cmd(ser, cmd, timeout=15)
        if not success:
            result = False
            break

        if progress_cb:
            bytes_written = min(chunk_idx * 180 // 2, len(content_bytes))
            progress_cb(bytes_written, len(content_bytes))

    if result and progress_cb:
        progress_cb(len(content_bytes), len(content_bytes))

    return result


def mkdirs_remote(ser, remote_path):
    """Create parent directories for a file path on the device."""
    dirname = os.path.dirname(remote_path)
    if not dirname or dirname == '.':
        return True

    parts = dirname.split('/')
    for i in range(1, len(parts) + 1):
        subdir = '/'.join(parts[:i])
        cmd = "import os;__import__('os').mkdir('%s')" % subdir
        send_cmd(ser, cmd)


# ---------------------------------------------------------------------------
# Diff computation — now hash-based
# ---------------------------------------------------------------------------

def compute_mode_diff(local_tree, remote_tree):
    """Compute the diff between local and remote file trees.

    Returns (only_local, common, only_remote) lists of paths.
    """
    only_local = []
    common = []
    only_remote = []

    all_paths = set(local_tree.keys()) | set(remote_tree.keys())

    for path in sorted(all_paths):
        in_local = path in local_tree
        in_remote = path in remote_tree

        if in_local and in_remote:
            common.append(path)
        elif in_local:
            only_local.append(path)
        elif in_remote:
            only_remote.append(path)

    return only_local, common, only_remote


def folder_is_empty(folder):
    """Check if a folder has no files at all."""
    for root, dirs, files in os.walk(folder):
        if files:
            return False
    return True


# ---------------------------------------------------------------------------
# Sync: upload (local -> device)
# ---------------------------------------------------------------------------

def sync_upload(ser, folder, remote_prefix='', diff_only=False, verbose=True):
    """Upload local files to device, deleting extras on device."""
    local_tree = list_local_tree(folder)
    timer_lap('list_local')
    remote_tree = list_device_tree(ser, remote_prefix)
    timer_lap('list_remote')

    only_local, common, only_remote = compute_mode_diff(local_tree, remote_tree)

    # Filter directories from only_remote
    only_remote_files = [p for p in only_remote if remote_tree.get(p) is not None]
    only_remote_dirs = [p for p in only_remote if remote_tree.get(p) is None]

    if diff_only:
        print("\n=== Diff: local -> device (upload mode) ===\n")
        if only_local:
            print("Files to upload (local only):")
            for p in only_local:
                print("  + {}  (hash: {})".format(p, local_tree.get(p, '')))
            print()
        if common:
            print("Files that exist on both sides:")
            for p in common:
                lhash = local_tree.get(p, '?')
                rhash = remote_tree.get(p, '?')
                status = ""
                if lhash != rhash:
                    status = " (DIFFERENT)"
                print("  = {}  local={} remote={}{}".format(p, lhash, rhash, status))
            print()
        if only_remote_files:
            print("Files on device to delete:")
            for p in only_remote_files:
                print("  ~ {}".format(p))
            print()
        if only_remote_dirs:
            print("Directories on device (not deleted):")
            for p in only_remote_dirs:
                print("  @ {}".format(p))
            print()
        if not only_local and not common and not only_remote:
            print("No differences found.")
        timer_lap('diff')
        timer_stop()
        return

    # Actual upload sync
    print("\nSyncing {} -> device filesystem (upload mode)\n".format(folder))
    synced = 0
    skipped = 0
    errors = 0

    for relpath in sorted(only_local + common):
        local_path = os.path.join(folder, relpath)
        remote_path = "{}/{}".format(remote_prefix, relpath) if remote_prefix else relpath

        try:
            lhash = local_tree[relpath]
            rhash = remote_tree.get(remote_path)

            if relpath in common and lhash == rhash:
                if verbose:
                    print("  = {} (unchanged, hash={})".format(relpath, lhash))
                skipped += 1
                continue

            with open(local_path, 'rb') as f:
                content = f.read()

            def _up_cb(written, total):
                if verbose:
                    print("\r  {} {}/{} bytes".format(relpath[:15].ljust(15), written, total), end='', flush=True)
                else:
                    if written % 64 == 0:
                        print("\r  {} {}/{} bytes".format(relpath[:15].ljust(15), written, total), end='', flush=True)

            if write_file_remote(ser, remote_path, content, progress_cb=_up_cb):
                synced += 1
                if verbose:
                    print("\r  > {} (hash={})".format(relpath, lhash))
            else:
                errors += 1
                if verbose:
                    print("  ! {} (write failed)".format(relpath))

        except Exception as e:
            errors += 1
            if verbose:
                print("  ! {} (error: {})".format(relpath, e))

    # Delete files on device that don't exist locally
    deleted_count = 0
    for remote_path in sorted(remote_tree.keys()):
        relpath = remote_path
        if remote_prefix and remote_path.startswith(remote_prefix + '/'):
            relpath = remote_path[len(remote_prefix) + 1:]

        if relpath not in local_tree and remote_tree.get(remote_path) is not None:
            cmd = "import os;os.remove('{}');print('OK')".format(remote_path)
            success, output = send_cmd(ser, cmd)
            if success and 'OK' in output:
                deleted_count += 1
                if verbose:
                    print("  < {}".format(remote_path))

    print("\nSync complete: {} uploaded, {} skipped, {} deleted, {} errors\n".format(
        synced, skipped, deleted_count, errors
    ))
    timer_lap('sync')
    timer_stop()
    return synced, skipped, deleted_count, errors


# ---------------------------------------------------------------------------
# Sync: download (device -> local)
# ---------------------------------------------------------------------------

def sync_download(ser, folder, remote_prefix='', diff_only=False, verbose=True):
    """Download device files to local, deleting extras on device."""
    local_tree = list_local_tree(folder)
    timer_lap('list_local')
    remote_tree = list_device_tree(ser, remote_prefix)
    timer_lap('list_remote')

    only_local, common, only_remote = compute_mode_diff(local_tree, remote_tree)

    if diff_only:
        print("\n=== Diff: device -> local (download mode) ===\n")
        if only_remote:
            print("Files to download (device only):")
            for p in only_remote:
                print("  + {}  (hash: {})".format(p, remote_tree.get(p, '')))
            print()
        if common:
            print("Files that exist on both sides:")
            for p in common:
                lhash = local_tree.get(p, '?')
                rhash = remote_tree.get(p, '?')
                status = ""
                if lhash != rhash:
                    status = " (DIFFERENT)"
                print("  = {}  local={} remote={}{}".format(p, lhash, rhash, status))
            print()
        if only_local:
            print("Local files to delete:")
            for p in only_local:
                print("  ~ {}".format(p))
            print()
        if not only_local and not common and not only_remote:
            print("No differences found.")
        timer_lap('diff')
        timer_stop()
        return

    # Actual download sync
    print("\nSyncing device filesystem -> {} (download mode)\n".format(folder))
    synced = 0
    skipped = 0
    errors = 0
    deleted_count = 0

    for relpath in sorted(only_remote + common):
        remote_path = "{}/{}".format(remote_prefix, relpath) if remote_prefix else relpath
        if remote_tree.get(remote_path) is None:
            continue

        local_path = os.path.join(folder, relpath)
        rhash = remote_tree.get(remote_path)
        lhash = local_tree.get(relpath, '')

        try:
            parent_dir = os.path.dirname(local_path)
            if parent_dir and not os.path.exists(parent_dir):
                os.makedirs(parent_dir, exist_ok=True)

            file_size = os.path.getsize(local_path) if os.path.exists(local_path) else 0

            def _dp_cb(written, total):
                if verbose:
                    print("\r  {} {}/{} bytes".format(relpath[:15].ljust(15), written, total), end='', flush=True)
                else:
                    if written % 64 == 0:
                        print("\r  {} {}/{} bytes".format(relpath[:15].ljust(15), written, total), end='', flush=True)

            success, remote_hex = read_file_remote(ser, remote_path, progress_cb=_dp_cb)
            if not success:
                errors += 1
                if verbose:
                    print("  ! {} (read failed)".format(relpath))
                continue

            remote_content = binascii.unhexlify(remote_hex)

            if os.path.exists(local_path):
                with open(local_path, 'rb') as f:
                    local_content = f.read()
                if local_content == remote_content:
                    if verbose:
                        print("\r  = {} (hash={})".format(relpath, lhash))
                    skipped += 1
                    continue

            with open(local_path, 'wb') as f:
                f.write(remote_content)
            synced += 1
            if verbose:
                print("\r  > {} (hash={})".format(relpath, rhash))

        except Exception as e:
            errors += 1
            if verbose:
                print("  ! {} (error: {})".format(relpath, e))

    # Delete local files not on device
    for local_path_rel in sorted(local_tree.keys()):
        remote_path = "{}/{}".format(remote_prefix, local_path_rel) if remote_prefix else local_path_rel
        on_device = remote_path in remote_tree
        if remote_prefix:
            on_device = on_device or local_path_rel in remote_tree
        if not on_device:
            local_full = os.path.join(folder, local_path_rel)
            try:
                os.remove(local_full)
                deleted_count += 1
                if verbose:
                    print("  < {}".format(local_path_rel))
            except Exception as e:
                if verbose:
                    print("  ! {} (delete error: {})".format(local_path_rel, e))

    print("\nSync complete: {} downloaded, {} skipped, {} deleted, {} errors\n".format(
        synced, skipped, deleted_count, errors
    ))
    timer_lap('sync')
    timer_stop()
    return synced, skipped, deleted_count, errors


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description='Sync local folder with MicroPython device filesystem',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument(
        'folder', nargs='?', default='src',
        help='Local folder to sync (default: src)'
    )
    parser.add_argument(
        'port', nargs='?', default='/dev/ttyACM0',
        help='Serial port (default: /dev/ttyACM0)'
    )
    parser.add_argument(
        '--diff', action='store_true',
        help='Only show differences, do not sync'
    )
    parser.add_argument(
        '--upload', action='store_true',
        help='Upload: local -> device (overwrites device with local)'
    )
    parser.add_argument(
        '--download', action='store_true',
        help='Download: device -> local (overwrites local with device)'
    )
    parser.add_argument(
        '--verbose', '-v', action='store_true',
        help='Verbose output'
    )
    parser.add_argument(
        '--baud', type=int, default=115200,
        help='Baud rate (default: 115200)'
    )
    parser.add_argument(
        '--timing', action='store_true',
        help='Show timing breakdown'
    )
    parser.add_argument(
        '--reboot', action='store_true',
        help='Reboot the device after synchronization'
    )

    args = parser.parse_args()

    timer_start(args.timing)
    if not os.path.isdir(args.folder):
        print("Error: '{}' is not a directory".format(args.folder), file=sys.stderr)
        sys.exit(1)

    verbose = args.verbose or not args.diff

    # Determine sync mode
    upload_mode = args.upload
    download_mode = args.download

    if not upload_mode and not download_mode:
        if folder_is_empty(args.folder):
            download_mode = True
        else:
            upload_mode = True

    if not upload_mode and not download_mode:
        upload_mode = True

    ser = None
    try:
        if verbose:
            if upload_mode:
                print("Mode: upload (local -> device)")
            else:
                print("Mode: download (device -> local)")
            print("Connecting to {} at {} baud...".format(args.port, args.baud))

        timer_lap('connect')
        ser = serial.Serial(args.port, args.baud, timeout=5)
        time.sleep(2)

        if verbose:
            print("Recovering REPL...")
        timer_lap('recover')
        recover_repl(ser)

        if verbose:
            print("Testing connection...")
        timer_lap('test')
        success, out = send_cmd(ser, "import os;print('ready')")
        if not success or 'ready' not in out.lower():
            if verbose:
                print("Warning: REPL test failed, attempting recovery...", file=sys.stderr)
            recover_repl(ser)
            success, out = send_cmd(ser, "import os;print('ready')")
            if not success:
                print("Error: Cannot communicate with device REPL", file=sys.stderr)
                sys.exit(1)

        timer_lap('cap_check')
        if verbose:
            print("Checking device capabilities...")
        cap_ok = check_device_capabilities(ser)
        if not cap_ok:
            print("Error: Device does not support required capabilities (hashlib.sha256, os.listdir).", file=sys.stderr)
            sys.exit(1)

        timer_lap('init')
        if upload_mode:
            sync_upload(ser, args.folder, diff_only=args.diff, verbose=verbose)
        else:
            sync_download(ser, args.folder, diff_only=args.diff, verbose=verbose)

        if args.reboot:
            if verbose:
                print("Rebooting device...")
            time.sleep(1)
            send_cmd(ser, "import machine;machine.reset()")
            if verbose:
                print("Device rebooted.")

    except serial.SerialException as e:
        print("Error: Cannot open serial port '{}': {}".format(args.port, e), file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        sys.exit(130)
    finally:
        if ser:
            try:
                ser.close()
            except Exception:
                pass


if __name__ == '__main__':
    main()
