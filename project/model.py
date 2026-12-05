"""Project persistence and content identities; independent of the GUI."""
from dataclasses import dataclass, field
from pathlib import Path
import hashlib, json, shutil, os, tempfile, re
from project.files import atomic_bytes, transaction, project_lock, filename, logical_name, directory

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'toolchain/inmos'
MAC_INSTALL = Path(os.environ.get('OVCL_MAC_INSTALL', str(ROOT)))
RUNTIME = MAC_INSTALL / 'runtime/t425-sim-macos/build/macos/t425-sim'
RUNTIME_SHA256 = 'e860cb3722c0ffd16dc08396f3326ee6451eb0d37c342c3186c1c6a06d49a220'

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Unique temp names avoid GUI/worker metadata-write collisions.
    fd, tmp = tempfile.mkstemp(prefix='.ovb-json-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
            stream.flush(); os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

@dataclass
class Project:
    path: Path
    name: str = 'Hello World'
    source: str = 'hello.occ'
    configuration: str = 'hello.pgm'
    target: str = 'T425'
    libraries: list = field(default_factory=lambda: ['hostio.lib', 'convert.lib'])
    extra_libraries: dict = field(default_factory=dict)
    entry_procedure: str = 'hello'
    visual_document: dict | None = None
    additional_entry_procedures: list[str] = field(default_factory=list)

    def __post_init__(self):
        self.path = Path(self.path).resolve()
        if self.target != 'T425':
            raise ValueError('Esta versão oferece o alvo T425.')
        for name in [self.source, self.configuration]:
            self.file(name)
        if self.libraries[:2] != ['hostio.lib', 'convert.lib']:
            raise ValueError('Preserve hostio.lib e convert.lib nessa ordem.')
        entries = self.additional_entry_procedures
        if not isinstance(entries, list):
            raise ValueError('As entradas OCCAM adicionais devem ser uma lista.')
        if entries:
            for entry in [self.entry_procedure, *entries]:
                if not isinstance(entry, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9.]*', entry):
                    raise ValueError('Nome de procedimento OCCAM inválido.')
            unit_names = {self.module.lower()}
            for entry in entries:
                if entry == self.entry_procedure or entry.lower() in unit_names:
                    raise ValueError(f'A entrada adicional conflita com outra unidade: {entry}')
                unit_names.add(entry.lower())

    @property
    def root(self): return self.path.parent

    @property
    def build_root(self): return self.root / '.ovb/builds'

    @property
    def module(self):
        import re
        module = Path(self.source).stem
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', module):
            raise ValueError('Use letras, números e sublinhado no nome do módulo.')
        return module

    def file(self, name):
        p = (self.root / name).resolve()
        p.relative_to(self.root)
        return p

    def data(self):
        return {'format': 'occam-visual-builder', 'version': 1,
                'name': self.name, 'target': self.target, 'source': self.source,
                'configuration': self.configuration, 'libraries': self.libraries,
                'extra_libraries': self.extra_libraries, 'entry_procedure': self.entry_procedure,
                **({'additional_entry_procedures': self.additional_entry_procedures}
                   if self.additional_entry_procedures else {}),
                **({'visual_document': self.visual_document} if self.visual_document else {})}

    def save(self): atomic_json(self.path, self.data())

    @classmethod
    def open(cls, path):
        data = json.loads(Path(path).read_text())
        if data.pop('format', None) != 'occam-visual-builder' or data.pop('version', None) != 1:
            raise ValueError('Formato de projeto não suportado.')
        return cls(Path(path), **data)

    @classmethod
    def create(cls, folder, name='Hello World', source_filename='hello.occ', template='hello',
               *, imported_source=None, entry_procedure=None):
        folder = directory(str(Path(folder).resolve()))
        name = logical_name(name)
        source_filename = filename(source_filename)
        if Path(source_filename).suffix.lower() != '.occ': raise ValueError('O fonte principal deve ser .occ.')
        if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
            raise ValueError('Escolha um diretório novo ou vazio; nenhum arquivo será sobrescrito.')
        folder.parent.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix='.ovb-project-', dir=folder.parent))
        existed = folder.exists()
        try:
            entry = entry_procedure or ('hello' if template == 'hello' else 'main')
            if not re.fullmatch(r'[A-Za-z][A-Za-z0-9.]*', entry):
                raise ValueError('Nome de procedimento OCCAM inválido.')
            source = cls.template(template) if imported_source is None else imported_source
            config = (ROOT / 'examples/hello/hello.pgm').read_text()
            config = config.replace('#USE "hello.cah"', '#USE "' + Path(source_filename).stem + '.cah"')
            if entry != 'hello': config = config.replace('hello ( fs, ts )', entry + ' ( fs, ts )')
            (stage / source_filename).write_bytes(source)
            (stage / 'hello.pgm').write_bytes(config.encode())
            candidate = cls(stage / 'project.occam.json', name=name, source=source_filename, entry_procedure=entry)
            candidate.save()
            if existed: folder.rmdir()  # only the previously checked empty directory
            os.replace(stage, folder)
            return cls.open(folder / 'project.occam.json')
        except Exception:
            if stage.exists(): shutil.rmtree(stage)  # owned transactional staging only
            if existed and not folder.exists(): folder.mkdir()
            raise

    @staticmethod
    def template(kind):
        if kind == 'hello':
            # Sealed R3 source, not an editable example used as a template source.
            return (ROOT / 'project/templates/hello.occ').read_bytes()
        if kind == 'empty':
            # Same homologated HOSTIO termination contract, with no textual output.
            source = (ROOT / 'project/templates/hello.occ').read_bytes()
            source = source.replace(b'PROC hello (', b'PROC main (', 1)
            return source.replace(b'    so.write.string.nl    (fs, ts, "Hello world...")', b'    SKIP', 1)
        raise ValueError('Template desconhecido.')

    def source_files(self):
        # No build outputs or prior boot images enter a new compilation.
        return sorted(p for p in self.root.rglob('*') if p.is_file()
                      and p.suffix.lower() in {'.occ', '.inc', '.pgm'}
                      and '.ovb' not in p.relative_to(self.root).parts)

    def inputs(self):
        paths = {str(p.relative_to(self.root)): p for p in self.source_files()}
        if self.source not in paths or self.configuration not in paths:
            raise ValueError('Fonte principal ou configuração ausente.')
        manifest = json.loads((ASSETS / 'manifest.json').read_text())
        for name, entry in manifest.items():
            p = ASSETS / name
            if not p.is_file():
                p = MAC_INSTALL / 'toolchain/inmos' / name
            if not p.is_file():
                raise FileNotFoundError(f'Toolchain INMOS ausente: {p}')
            if sha(p) != entry['sha256']:
                raise ValueError(f'Integridade da toolchain inválida: {name}')
            if name in paths and sha(paths[name]) != sha(p):
                raise ValueError(f'Arquivo conflita com a toolchain: {name}')
            paths[name] = p
        for name, location in self.extra_libraries.items():
            if Path(name).name != name or not name.lower().endswith('.lib'):
                raise ValueError('Nome de biblioteca inválido.')
            if name in manifest: raise ValueError('Não substitua bibliotecas homologadas.')
            p = Path(location)
            paths[name] = (p if p.is_absolute() else self.file(location)).resolve(strict=True)
        for name in self.libraries:
            if name not in paths: raise ValueError(f'Biblioteca ausente: {name}')
        return paths

    def identity(self):
        if self.visual_document:
            from visual.codegen import generate
            from visual.serialization import open_document, semantic_identity
            visual = open_document(self.file(self.visual_document['path']))
            if semantic_identity(visual) != self.visual_document['semantic_sha256']:
                raise ValueError('Visual model changed. Generate Source and build again.')
            source, _ = generate(visual)
            if (self.entry_procedure != visual.root.props['entry']
                    or self.file(self.source).read_bytes() != source.encode('utf-8')):
                raise ValueError('The primary source differs from the visual model. Generate Source again.')
        hashes = {n: sha(p) for n, p in self.inputs().items()}
        payload = {'project': self.data(), 'inputs': hashes, 'runtime_sha256': sha(RUNTIME)}
        if payload['runtime_sha256'] != RUNTIME_SHA256:
            raise ValueError('O runtime não corresponde à versão aprovada.')
        fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        return fingerprint, payload

    def save_as(self, folder, name=None):
        folder = directory(str(Path(folder).resolve()))
        if folder == self.root: raise ValueError('Escolha outra pasta.')
        if folder.is_relative_to(self.root): raise ValueError('Escolha uma pasta independente, fora do projeto atual.')
        if folder.exists() and any(folder.iterdir()): raise ValueError('Escolha um diretório novo ou vazio.')
        name = logical_name(name or self.name)
        folder.parent.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix='.ovb-copy-', dir=folder.parent))
        existed = folder.exists()
        try:
            for p in self.source_files():
                q = stage / p.relative_to(self.root); q.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(p, q)
            for p in self.root.rglob('*.occvis.json'):
                if p.is_file() and '.ovb' not in p.relative_to(self.root).parts:
                    q = stage / p.relative_to(self.root)
                    q.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, q)
            extras = {}
            for lib, location in self.extra_libraries.items():
                source = Path(location) if Path(location).is_absolute() else self.file(location)
                q = stage / 'libraries' / lib; q.parent.mkdir(exist_ok=True); shutil.copy2(source, q)
                extras[lib] = 'libraries/' + lib
            new = Project(stage / self.path.name, name, self.source, self.configuration,
                          self.target, list(self.libraries), extras, self.entry_procedure, self.visual_document,
                          additional_entry_procedures=list(self.additional_entry_procedures))
            new.save()
            if existed: folder.rmdir()
            os.replace(stage, folder)
            return Project.open(folder / self.path.name)
        except Exception:
            if stage.exists(): shutil.rmtree(stage)
            if existed and not folder.exists(): folder.mkdir()
            raise

    def _commit(self, data, writes, deletes=()):
        writes = dict(writes)
        writes[self.path] = (json.dumps({'format':'occam-visual-builder','version':1, **data},
                                      ensure_ascii=False, indent=2) + '\n').encode()
        with project_lock(self): transaction(writes, deletes)
        for key, value in data.items():
            if key not in ['format', 'version']: setattr(self, key, value)

    def select_configuration(self, name):
        candidate = Path(name)
        if candidate.is_absolute() or ".." in candidate.parts:
            raise ValueError('Indique um PGM relativo à pasta do projeto.')
        path = self.file(candidate)
        if path.suffix.lower() != '.pgm' or path not in self.source_files():
            raise ValueError('O PGM precisa existir entre os arquivos do projeto.')
        configuration = path.relative_to(self.root).as_posix()
        if configuration != self.configuration:
            self._commit({**self.data(), 'configuration': configuration}, {})
        return configuration

    def write_generated_configuration(self, name, content):
        candidate = Path(name)
        if (candidate.is_absolute() or ".." in candidate.parts
                or ".ovb" in candidate.parts or candidate.suffix.lower() != ".pgm"):
            raise ValueError('Informe um caminho .pgm relativo à pasta do projeto.')
        path = self.root / candidate
        self.file(candidate)
        payload = content.encode("utf-8")
        with project_lock(self):
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise ValueError('Escolha um novo arquivo .pgm.')
            if path.exists():
                if path.read_bytes() != payload:
                    raise ValueError('O PGM já existe com outro conteúdo. Escolha outro nome.')
            else:
                atomic_bytes(path, payload)
        return candidate.as_posix()

    def configuration_for(self, new_source, new_entry=None):
        old = Path(self.source).stem
        new = Path(new_source).stem
        config = self.file(self.configuration).read_bytes().decode('utf-8')
        pattern = r'(?m)^(\s*#USE\s+")' + re.escape(old) + r'\.cah("[^\n]*)$'
        config, count = re.subn(pattern, lambda m: m[1] + new + '.cah' + m[2], config)
        if count != 1: raise ValueError('PGM personalizado: atualize explicitamente a referência #USE antes de trocar a entrada.')
        if new_entry and new_entry != self.entry_procedure:
            pattern = r'(?m)^(\s*)' + re.escape(self.entry_procedure) + r'(?=\s*\(\s*fs\s*,\s*ts\s*\))'
            config, count = re.subn(pattern, lambda m: m[1] + new_entry, config)
            if count != 1: raise ValueError('Não foi possível identificar uma única chamada de entrada no PGM.')
        return config.encode()

    def copy_document(self, old, target, content):
        old, target = Path(old).resolve(), Path(target).resolve()
        target.relative_to(self.root)
        data = self.data()
        writes = {target: content}
        if old == self.file(self.source) and target != old:
            if target.suffix.lower() != '.occ': raise ValueError('O fonte principal deve permanecer .occ.')
            relative = str(target.relative_to(self.root))
            writes[self.file(self.configuration)] = self.configuration_for(relative)
            data['source'] = relative
        elif old == self.file(self.configuration) and target != old:
            if target.suffix.lower() != '.pgm': raise ValueError('A configuração deve permanecer .pgm.')
            data['configuration'] = str(target.relative_to(self.root))
        self._commit(data, writes)

    def rename_file(self, old, target):
        old, target = Path(old).resolve(), Path(target).resolve()
        old.relative_to(self.root); target.relative_to(self.root)
        if target.exists(): raise ValueError('Já existe um arquivo com esse nome.')
        data = self.data(); writes = {target: old.read_bytes()}
        if old == self.file(self.source):
            if target.suffix.lower() != '.occ': raise ValueError('O fonte principal deve permanecer .occ.')
            relative = str(target.relative_to(self.root)); data['source'] = relative
            writes[self.file(self.configuration)] = self.configuration_for(relative)
        if old == self.file(self.configuration):
            if target.suffix.lower() != '.pgm': raise ValueError('A configuração deve permanecer .pgm.')
            data['configuration'] = str(target.relative_to(self.root))
        self._commit(data, writes, [old])

    def rename(self, name):
        data = self.data(); data['name'] = logical_name(name)
        self._commit(data, {})

    def set_main(self, path, entry):
        relative = str(Path(path).resolve().relative_to(self.root))
        if Path(relative).suffix.lower() != '.occ': raise ValueError('Selecione um fonte .occ.')
        names = re.findall(r'(?m)^\s*PROC\s+([A-Za-z][A-Za-z0-9_]*)\s*\(', self.file(relative).read_text())
        if entry not in names: raise ValueError('O procedimento informado não foi encontrado no fonte.')
        data = self.data(); data.update(source=relative, entry_procedure=entry, visual_document=None)
        self._commit(data, {self.file(self.configuration): self.configuration_for(relative, entry)})
