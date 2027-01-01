"""Bounded board state. All mutations run under the existing hardware lock."""
from contextlib import closing
import hashlib
import json
import struct
import os
from pathlib import Path
import shutil
import sqlite3
import zlib

MIB = 1024**2
HOT_RECORDS = 128
HOT_BYTES = 4 * MIB
ARCHIVE_LIMIT = 512 * MIB
CAPTURE_LIMIT = 32 * MIB
RECEIPTS = 4096
FILTER_BYTES = 32 * MIB
RESERVES = {'stop': 8 * MIB, 'append': 2 * MIB}
TERMINAL = {'DONE', 'REJECTED', 'FAILED'}
TABLES = ('operations', 'legacy_operations')


def provision(root):
    """Allocate real tmpfs pages before enabling new work, never in STOP."""
    directory = root / 't510-model-operations'
    directory.mkdir(exist_ok=True)
    _allocate_filter(directory)
    for name, size in RESERVES.items():
        with (root / ('.t510-reserve-' + name)).open('ab') as f:
            os.posix_fallocate(f.fileno(), 0, size)


def release(root, name):
    reserve = root / ('.t510-reserve-' + name)
    if reserve.exists() and shutil.disk_usage(root).free < RESERVES[name]:
        reserve.unlink()


def health(root):
    free = shutil.disk_usage(root).free
    ready = all((root / ('.t510-reserve-' + name)).exists()
                and (root / ('.t510-reserve-' + name)).stat().st_blocks * 512 >= size
                for name, size in RESERVES.items())
    return dict(available_bytes=free, control_reserve_ready=ready,
                state='HEALTHY' if ready and free >= 32*MIB else 'PRESSURE',
                append_receipt_window=RECEIPTS)


def archive(root):
    if root == Path('/run'):
        boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        return Path('/var/lib/t510-agent') / ('history-' + boot + '.sqlite')
    return root / 'history.sqlite'


def lookup(path, state, table, op):
    record = state.get(table, {}).get(op)
    if record is not None or not state.get('archived_operations') or not isinstance(op, str):
        return record
    # The negative cache is published before the compact checkpoint. Only
    # possible hits (or an absent cache) need to open the cold database.
    cache = Path(path).with_suffix('.ids')
    if cache.exists() and state.get('archive_filter'):
        with cache.open('rb', buffering=0) as bits:
            if not all(os.pread(bits.fileno(), 1, offset)[0] & mask
                       for offset, mask in _positions(op, MIB)):
                return None
    # Never silently create an empty history on a failed mount.
    db = archive(Path(path).parent)
    with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as conn:
        row = conn.execute('SELECT digest, payload FROM receipts WHERE journal=? AND name=? AND id=?',
                           (Path(path).name, table, op)).fetchone()
    if row is None:
        return None
    raw = zlib.decompress(row[1])
    if hashlib.sha256(raw).digest() != row[0]:
        raise RuntimeError('archived receipt checksum mismatch')
    return json.loads(raw)


def index_ids(path, state, ops=None):
    cache = path.with_suffix('.ids')
    if ops is None or not state.get('archive_filter') or not cache.exists():
        with closing(sqlite3.connect(archive(path.parent).as_uri() + '?mode=ro', uri=True)) as conn:
            ops = [row[0] for row in conn.execute('SELECT id FROM receipts WHERE journal=?', (path.name,))]
        bits = bytearray(MIB)
    else:
        bits = bytearray(cache.read_bytes())
    for op in ops:
        for offset, mask in _positions(op, MIB):
            bits[offset] |= mask
    temp = cache.with_suffix('.ids.pending')
    temp.write_bytes(bits)
    temp.replace(cache)
    state['archive_filter'] = True


def compact(path, state, *, force=False):
    """Seal completed control evidence before dropping its hot index and file.

    Unfinished rows, owner, session high-water marks and calibration bindings
    stay in the checkpoint. Repeating an interrupted transfer is idempotent.
    """
    from . import t510_science_control as journal
    path = Path(path)
    rows = [(name, op, r) for name in TABLES for op, r in state.get(name, {}).items()
            if r['state'] in TERMINAL]
    if not rows or (not force and len(rows) < HOT_RECORDS and
                    sum(r.get('record_ref', {}).get('bytes', 0) for _, _, r in rows) < HOT_BYTES
                    and path.stat().st_size < MIB):
        return state
    db = archive(path.parent)
    next_state = dict(state, archived_operations=True)
    for name in TABLES:
        if name in state:
            next_state[name] = dict(state[name])
    remove = set()
    # A fresh PYNQ image may lack the archive directory. All journals in
    # this boot share one database. Never recreate it once indexed.
    indices = {path.with_suffix('.ids')} | {
        path.parent / (name + '.ids') for name in ('science', 'receiver-models', 'source-models')
    }
    indexed = state.get('archived_operations') or any(index.exists() for index in indices)
    if not indexed:
        db.parent.mkdir(mode=0o750, exist_ok=True)
    mode = 'rw' if indexed else 'rwc'
    with closing(sqlite3.connect(db.as_uri() + '?mode=' + mode, uri=True)) as conn, conn:
        conn.execute('PRAGMA max_page_count=%d' % (ARCHIVE_LIMIT // conn.execute('PRAGMA page_size').fetchone()[0]))
        conn.execute('CREATE TABLE IF NOT EXISTS receipts(journal,name,id,digest,payload,PRIMARY KEY(journal,name,id)) WITHOUT ROWID')
        for name, op, record in rows:
            ref = record.get('record_ref')
            if ref:
                file = journal._record_path(path, ref['sha256'])
                raw = file.read_bytes()
                if len(raw) != ref['bytes'] or hashlib.sha256(raw).hexdigest() != ref['sha256']:
                    raise RuntimeError('invalid archived evidence')
                remove.add(file)
            else:
                raw = journal.canonical(record).encode()
            key = (path.name, name, op)
            digest = hashlib.sha256(raw).digest()
            old = conn.execute('SELECT digest FROM receipts WHERE journal=? AND name=? AND id=?', key).fetchone()
            if old is None:
                conn.execute('INSERT INTO receipts VALUES (?,?,?,?,?)', (*key, digest, zlib.compress(raw, 1)))
            elif old[0] != digest:
                raise RuntimeError('immutable operation conflict')
            del next_state[name][op]
    index_ids(path, next_state, (op for _, op, _ in rows))
    journal.save(path, next_state)
    for file in remove:
        file.unlink(missing_ok=True)
    return next_state


def prepare(path, state, action):
    root = Path(path).parent
    if action in ('cancel', 'reset', 'stop', 'stop-control'):
        release(root, 'stop')
        # Normal STOPs must also age out. A full archive must not block a
        # controlled shutdown when the unarchived checkpoint can still fit.
        try:
            return compact(path, state)
        except (OSError, sqlite3.Error):
            return state
    if root == Path('/run'):
        provision(root)
        if shutil.disk_usage(root).free < 32 * MIB:
            raise RuntimeError('runtime storage pressure; preserving control reserve')
    if action == 'timing-capture':
        used = sum(p.stat().st_blocks * 512 for p in (root / 'science-captures').glob('*.json'))
        if used + 2*MIB > CAPTURE_LIMIT:
            raise RuntimeError('archive timing captures before collecting more')
    state = compact(path, state)
    if Path(path).exists() and Path(path).stat().st_size > 2*MIB:
        raise RuntimeError('control checkpoint requires reconciliation')
    return state


def _positions(operation, size=FILTER_BYTES):
    # Same layout as the Rust receipt reader. False positives fail closed.
    digest = hashlib.sha512(operation.encode()).digest()
    for word in struct.unpack('<16I', digest):
        bit = word % (size * 8)
        yield bit // 8, 1 << (bit % 8)


def retired(directory, operation):
    try:
        bits = (directory / '.retired').open('rb', buffering=0)
    except FileNotFoundError:
        return False
    with bits:
        if os.fstat(bits.fileno()).st_size != FILTER_BYTES:
            raise RuntimeError('invalid receipt retirement filter')
        return all(os.pread(bits.fileno(), 1, offset)[0] & mask
                   for offset, mask in _positions(operation))


def admit_receipt(path, *, stopping=False):
    """Trim only terminal append receipts. No change to a pending pointer.

    The directory is bounded. Scan timestamps only when recycling a batch.
    Mark IDs *before* unlink so even changed payloads cannot reuse retired IDs.
    """
    from . import t510_science_control as journal
    directory = path.parent
    root = directory.parent
    release(root, 'stop' if stopping else 'append')
    directory.mkdir(exist_ok=True)
    if retired(directory, path.stem):
        raise RuntimeError('operation outside receipt window; reconcile without replay')
    names = os.listdir(directory)
    if len(names) < RECEIPTS:
        return
    pinned = {journal.load(root / (k + '-models.append.json')).get('operation_id')
              for k in ('source', 'receiver')}
    files = sorted((directory / n for n in names if n.endswith('.json')),
                   key=lambda f: f.stat().st_mtime_ns)
    victims = []
    mirrors = []
    for f in files:
        if f.stem in pinned:
            continue
        receipt = journal.load(f)
        if (receipt.get('operation_id') == f.stem and receipt.get('action') == 'append'
                and receipt.get('state') in ('DONE', 'REJECTED')):
            victims.append(f)
        elif (receipt.get('operation_id') == f.stem and receipt.get('request_hash_kind') == 'legacy'
              and receipt.get('state') == 'DONE'):
            # This is a fast read mirror. Keep the authoritative control
            # journal (including its original UUID) for exact STOP replay.
            science = root / 'science.json'
            record = lookup(science, journal.load(science), 'legacy_operations', f.stem)
            if (record and record.get('state') == 'DONE' and record.get('command') == 'stop-control'
                    and record['sha256'] == receipt['request_sha256']):
                mirrors.append(f)
        if len(victims) + len(mirrors) >= max(1, RECEIPTS // 16):
            break
    for mirror in mirrors:
        mirror.unlink()
    if not victims:
        if mirrors or stopping:
            return
        raise RuntimeError('receipt store pinned; reconcile before more appends')
    bitmap = _allocate_filter(directory)
    with bitmap.open('r+b', buffering=0) as bits:
        for f in victims:
            for offset, mask in _positions(f.stem):
                bits.seek(offset)
                value = bits.read(1)[0]
                bits.seek(offset)
                bits.write(bytes([value | mask]))
        os.fsync(bits.fileno())
    for f in victims:
        f.unlink()


def _allocate_filter(directory):
    bitmap = directory / '.retired'
    if not bitmap.exists():
        temp = directory / '.retired.pending'
        try:
            with temp.open('wb') as bits:
                os.posix_fallocate(bits.fileno(), 0, FILTER_BYTES)
            temp.replace(bitmap)
        finally:
            temp.unlink(missing_ok=True)
    return bitmap
