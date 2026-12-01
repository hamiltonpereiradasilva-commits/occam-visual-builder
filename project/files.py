"""Atomic document IO and rollback for application-level file operations."""
from pathlib import Path
from contextlib import contextmanager
import os, tempfile, fcntl, stat

ROOT = Path(__file__).resolve().parents[1]

def protected(path):
    path = Path(path).resolve()
    roots = [ROOT / 'runtime', ROOT / 'toolchain/inmos', Path.home() / 'T425_OUTPUT',
             ROOT / 'tests/vob001-baseline', ROOT / 'tests/vob002-build-chain',
             ROOT / 'tests/vob003-toolchain', Path('/work/t425-canonical')]
    return any(path.is_relative_to(p.resolve()) for p in roots)

def filename(value, extension='.occ'):
    value = value.strip()
    if not value or value in {'.', '..'} or '/' in value or '\\' in value or '\x00' in value:
        raise ValueError('Informe somente o nome do arquivo, sem caminho.')
    if not Path(value).suffix: value += extension
    if Path(value).suffix.lower() not in {'.occ', '.inc', '.pgm'}:
        raise ValueError('Extensão permitida: .occ, .inc ou .pgm.')
    if Path(value).suffix.lower() == '.occ':
        import re
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', Path(value).stem):
            raise ValueError('O nome OCCAM deve começar por letra e usar letras, números ou _.')
    return value

def logical_name(value):
    value = value.strip()
    if not value or value in {'.', '..'} or '/' in value or '\\' in value or '\x00' in value:
        raise ValueError('Informe um nome de projeto, sem separadores de caminho.')
    return value

def directory(value):
    p = Path(value).expanduser()
    if not p.is_absolute(): raise ValueError('Informe um diretório absoluto.')
    if protected(p): raise ValueError('Diretório protegido; escolha uma pasta de projetos.')
    return p.resolve()

def preflight(path):
    p = Path(path)
    if protected(p): raise PermissionError('Arquivo protegido: ' + str(p))
    if p.is_symlink(): raise ValueError('Gravação por link simbólico não permitida.')
    if p.exists() and (not p.is_file() or not p.stat().st_mode & 0o222 or not os.access(p, os.W_OK)):
        raise PermissionError('Arquivo sem permissão de gravação: ' + str(p))
    parent = p.parent
    while not parent.exists(): parent = parent.parent
    if not parent.stat().st_mode & 0o222 or not os.access(parent, os.W_OK):
        raise PermissionError('Diretório sem permissão de gravação: ' + str(parent))

def atomic_bytes(path, data):
    path = Path(path)
    preflight(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
    fd, temp = tempfile.mkstemp(prefix='.ovb-write-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        os.chmod(temp, mode)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp): os.unlink(temp)

def transaction(writes, deletes=()):
    """Preflight all destinations, then roll back on a recoverable IO failure."""
    paths = list(dict.fromkeys([*writes, *deletes]))
    for p in paths: preflight(p)
    before = {p: (p.read_bytes(), stat.S_IMODE(p.stat().st_mode)) if p.exists() else None for p in paths}
    applied = []
    try:
        for p, data in writes.items():
            atomic_bytes(p, data); applied.append(p)
        for p in deletes:
            p.unlink(); applied.append(p)
    except Exception:
        for p in reversed(applied):
            if before[p] is None:
                if p.exists(): p.unlink()
            else:
                atomic_bytes(p, before[p][0]); p.chmod(before[p][1])
        raise

@contextmanager
def project_lock(project):
    path = project.root / '.ovb/active.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = path.open('a+')
    try:
        try: fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: raise ValueError('O projeto está em execução; pare antes de alterar sua estrutura.')
        yield
    finally:
        fcntl.flock(stream, fcntl.LOCK_UN); stream.close()
