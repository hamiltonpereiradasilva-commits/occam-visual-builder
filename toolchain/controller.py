"""Asynchronous, GUI-independent controller of the R3 INMOS recipe."""
from enum import Enum
from pathlib import Path
from queue import Queue
import codecs, datetime, fcntl, json, os, re, subprocess, sys, threading, time, uuid, traceback
from project.model import ROOT, RUNTIME, RUNTIME_SHA256, atomic_json, sha
from toolchain.linkusb_bulk import ENDPOINTS, USB_BULK

class State(str, Enum):
    IDLE = 'IDLE'
    BUILDING = 'BUILDING'
    BUILD_SUCCESS = 'BUILD_SUCCESS'
    BUILD_FAILED = 'BUILD_FAILED'
    RUNNING = 'RUNNING'
    RUN_SUCCESS = 'RUN_SUCCESS'
    RUN_FAILED = 'RUN_FAILED'
    CANCELLED = 'CANCELLED'

class ProjectBusy(RuntimeError): pass
class StaleImage(RuntimeError): pass

def read_linkusb_telemetry(path):
    try:
        reading = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(reading, dict):
        return None
    sent, received = (reading.get(key) for key in ('bytes_sent', 'bytes_received'))
    status = reading.get('status', 'UNBOUND')
    if status not in ('CONNECTED', 'UNBOUND'):
        return None
    if not all(type(value) is int and value >= 0 for value in (sent, received)):
        return None
    report = {'bytes_sent': sent, 'bytes_received': received, 'status': status, 'report': str(path)}
    port = reading.get('port')
    if type(port) is int and 0 <= port < len(ENDPOINTS):
        report['port'] = port
    ports = reading.get('ports')
    if isinstance(ports, dict):
        report['ports'] = {
            key: record for key, record in ports.items()
            if key in {str(index) for index in range(len(ENDPOINTS))}
            and isinstance(record, dict) and record.keys() == {'tx', 'rx', 'ack'}
            and all(type(value) is int and value >= 0 for value in record.values())
        }
    return report

class Controller:
    def __init__(self, project):
        self.project = project
        self.events = Queue()
        self.state = State.IDLE
        self.worker = None
        self.process = None
        self.cancel_event = threading.Event()
        self.last_result = None
        self.started = None
        self.current_stage = ''
        self.active_directory = None
        self.cancel_requested_utc = None
        self.last_success = None
        path = project.root / '.ovb/state.json'
        if path.exists():
            self.last_success = json.loads(path.read_text()).get('last_success')
            if self.last_success:
                try:
                    self.verified_image()
                    self.state = State.BUILD_SUCCESS
                except (ValueError, OSError, StaleImage):
                    self.last_success = None

    @property
    def busy(self): return self.worker is not None and self.worker.is_alive()

    def emit(self, kind, **data): self.events.put({'kind': kind, **data})

    def set_state(self, state):
        self.state = state
        self.emit('state', state=state.value)

    def persist(self):
        atomic_json(self.project.root / '.ovb/state.json',
                    {'state': self.state.value, 'last_success': self.last_success})

    def invalidate(self):
        self.last_success = None
        if not self.busy: self.set_state(State.IDLE)
        self.persist()

    def _start(self, operation, *, physical=False, port=0):
        if self.busy: raise ProjectBusy('Já há uma execução neste projeto.')
        self.cancel_event.clear()
        self.cancel_requested_utc = None
        self.active_directory = None
        self.started = time.monotonic()
        self.current_stage = ''
        self.worker = threading.Thread(target=self._execute, args=(operation, physical, port), daemon=True)
        self.set_state(State.BUILDING if operation == 'build' else State.RUNNING)
        self.worker.start()

    def build(self):
        if self.busy: raise ProjectBusy('Já há uma execução neste projeto.')
        self.last_success = None
        self.persist()  # a failed or cancelled build never exposes an older image
        self._start('build')

    def verified_image(self):
        if not self.last_success:
            raise StaleImage('Compile o projeto antes de executar.')
        identity, _ = self.project.identity()
        record = self.last_success
        image = Path(record['image']).resolve()
        image.relative_to(self.project.build_root.resolve())
        if identity != record['fingerprint'] or not image.is_file() or sha(image) != record['sha256']:
            raise StaleImage('A imagem está desatualizada ou foi alterada. Compile novamente.')
        return image

    def run(self, *, physical=False, port=0):
        if type(port) is not int or not 0 <= port < len(ENDPOINTS) or (port and physical != USB_BULK):
            raise ValueError("A seleção de porta requer LinkUSB Bulk e uma porta válida.")
        if self.busy: raise ProjectBusy('Já há uma execução neste projeto.')
        try: self.verified_image()
        except Exception:
            self.set_state(State.RUN_FAILED)
            self.persist()
            raise
        self._start('run', physical=physical, port=port)

    def stop(self):
        # The worker terminates only the Popen instance owned by this task.
        if self.busy:
            self.cancel_requested_utc = datetime.datetime.now(datetime.timezone.utc).isoformat()
            if self.active_directory:
                atomic_json(self.active_directory / 'cancel-request.json',
                            {'requested_utc': self.cancel_requested_utc,
                             'owned_pid': self.process.pid if self.process else None,
                             'request_thread': threading.current_thread().name,
                             'caller_stack': traceback.format_stack(limit=8)})
            self.cancel_event.set()
            self.emit('diagnostic', message='Cancelamento solicitado para esta execução.')

    def wait(self, timeout=None):
        if self.worker: self.worker.join(timeout)
        return self.last_result

    def _lock(self):
        path = self.project.root / '.ovb/active.lock'
        path.parent.mkdir(parents=True, exist_ok=True)
        stream = path.open('a+')
        try: fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            stream.close()
            raise ProjectBusy('Outro processo está usando o build deste projeto.')
        return stream

    def _execute(self, operation, physical=False, port=0):
        lock = None
        run_dir = None
        outcome = {'operation': operation, 'stages': [], 'status': 'FAILED'}
        if operation == 'run':
            outcome['physical'] = bool(physical)
        try:
            lock = self._lock()
            fingerprint, identity = self.project.identity()
            run_dir = self.project.build_root / (datetime.datetime.now().strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8])
            run_dir.mkdir(parents=True, exist_ok=False)
            self.active_directory = run_dir
            (run_dir / 'logs').mkdir()
            outcome.update(directory=str(run_dir), fingerprint=fingerprint, inputs=identity)
            atomic_json(run_dir / 'input-manifest.json', identity)
            if operation == 'build':
                work = run_dir / 'work'
                work.mkdir()
                for name, source in self.project.inputs().items():
                    target = work / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(source.read_bytes())
                    if sha(target) != identity['inputs'][name]:
                        raise RuntimeError('Entrada mudou durante o snapshot: ' + name)
                m = self.project.module
                link_args = ['ILINK.BTL', '/ta', m + '.tah', *self.project.libraries, '/f', 'occama.lnk']
                primary_entry = ['/me', self.project.entry_procedure] if self.project.additional_entry_procedures else []
                stages = [
                    ('OC', ['OC.BTL', self.project.source[:-4], '/ta', '/h', '/o', m + '.tah'], m + '.tah', 4800),
                    ('ILIST', ['ILIST.BTL', '/t', '/o', m + '-tah.lst', m + '.tah'], m + '-tah.lst', 900),
                    ('ILINK', [*link_args, *primary_entry, '/o', m + '.cah'], m + '.cah', 900),
                ]
                for entry in self.project.additional_entry_procedures:
                    artifact = entry + '.cah'
                    stages.append(('ILINK_' + entry, [*link_args, '/me', entry, '/o', artifact], artifact, 900))
                stages.extend([
                    ('OCCONF', ['OCCONF.BTL', self.project.configuration, '/o', m + '.cfb'], m + '.cfb', 900),
                    ('ICOLLECT', ['ICOLLECT.BTL', m + '.cfb', '/o', m + '-new.btl'], m + '-new.btl', 900),
                ])
            else:
                image = self.verified_image()
                work = image.parent
                stages = [('RUN', [image.name], None, 120)]
            for stage, args, product, timeout in stages:
                if self.cancel_event.is_set(): raise InterruptedError('Execução cancelada.')
                result = self._stage(
                    run_dir, stage, args, work, product, timeout,
                    physical=physical if stage == 'RUN' else False, port=port,
                )
                outcome['stages'].append(result)
                atomic_json(run_dir / 'result.json', outcome)
                if result['cancelled']: raise InterruptedError('Execução cancelada.')
                if not result['success']:
                    raise RuntimeError(f'{stage} falhou. Consulte os diagnósticos e os logs integrais.')
            if operation == 'build':
                now, _ = self.project.identity()
                if now != fingerprint:
                    raise StaleImage('Os fontes ou a configuração mudaram durante o build. Compile novamente.')
                image = work / (self.project.module + '-new.btl')
                self.last_success = {'image': str(image), 'sha256': sha(image),
                                     'fingerprint': fingerprint, 'build': str(run_dir)}
            else:
                if self.project.identity()[0] != fingerprint:
                    raise StaleImage('As entradas mudaram durante a execução.')
            outcome['status'] = 'SUCCESS'
            self.set_state(State.BUILD_SUCCESS if operation == 'build' else State.RUN_SUCCESS)
        except InterruptedError as error:
            outcome.update(status='CANCELLED', error=str(error))
            if operation == 'build': self.last_success = None
            self.set_state(State.CANCELLED)
            self.emit('diagnostic', message=str(error))
        except Exception as error:
            outcome.update(error=str(error), error_type=type(error).__name__)
            if operation == 'build': self.last_success = None
            self.set_state(State.BUILD_FAILED if operation == 'build' else State.RUN_FAILED)
            self.emit('diagnostic', message=str(error))
        finally:
            if run_dir:
                outcome['finished_utc'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
                atomic_json(run_dir / 'result.json', outcome)
            self.last_result = outcome
            if lock:
                self.persist()
                fcntl.flock(lock, fcntl.LOCK_UN)
                lock.close()
            self.process = None
            self.current_stage = ''
            self.emit('done', result=outcome)

    def _stage(self, directory, stage, arguments, cwd, product, timeout, *, physical=False, port=0):
        if sha(RUNTIME) != RUNTIME_SHA256: raise ValueError('Runtime não aprovado.')
        target = cwd / product if product else None
        if target and target.exists(): raise ValueError('Artefato já existia antes da etapa.')
        files_before = {str(p.relative_to(cwd)) for p in cwd.rglob('*') if p.is_file()}
        command = [str(RUNTIME), '-sz', '-sl', 'T425SIM0', '-sb', *arguments]
        env = os.environ.copy()
        env.update(IBOARDSIZE='#400000', T425_ISERVER_SPID_PROFILE='compat-v14')
        for key in ['T425_VM09_BACKEND', 'T425_SIM_SMOKE_ON_COMMAND', 'LD_PRELOAD',
                    'DYLD_INSERT_LIBRARIES', 'OCARG', 'ILINKARG', 'OCCONFARG',
                    'ICOLLECTARG', 'ILISTARG', 'ISEARCH']:
            env.pop(key, None)
        usb_report = None
        if physical:
            usb_report = directory / 'logs' / 'linkusb.json'
            env['T425_VM09_BACKEND'] = USB_BULK if physical == USB_BULK else 'USB_VENDOR'
            env['T425_LINKUSB_TELEMETRY_FILE'] = str(usb_report)
            if physical == USB_BULK:
                env['PYTHONPATH'] = str(ROOT)
                command = [sys.executable, '-m', 'toolchain.linkusb_bulk', *arguments, '--no-reset']
                if port:
                    command.extend(['--port', str(port), '--boot-block-size', '1'])
        self.current_stage = stage
        self.emit('stage', stage=stage, command=command)
        start = time.monotonic()
        result = {'stage': stage, 'command': command, 'cwd': str(cwd),
                  'started_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  'environment': {'IBOARDSIZE': '#400000', 'T425_ISERVER_SPID_PROFILE': 'compat-v14',
                                  'T425_VM09_BACKEND': env.get('T425_VM09_BACKEND', 'unset')}, 'timeout_seconds': timeout}
        process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   bufsize=0, start_new_session=True)
        self.process = process
        result['pid'] = process.pid
        atomic_json(directory / 'logs' / (stage + '.launch.json'), result)
        paths = {}
        def drain(stream, name):
            path = directory / 'logs' / (stage + '.' + name)
            paths[name] = path
            decoder = codecs.getincrementaldecoder('utf-8')('replace')
            with path.open('wb') as log:
                while True:
                    block = os.read(stream.fileno(), 8192)
                    if not block: break
                    log.write(block)
                    log.flush()
                    self.emit('output', stream=name, stage=stage, text=decoder.decode(block))
            stream.close()
        readers = [threading.Thread(target=drain, args=(stream, name), daemon=True)
                   for stream, name in [(process.stdout, 'stdout'), (process.stderr, 'stderr')]]
        for reader in readers: reader.start()
        cancelled = timed_out = False
        last_usb = None
        usb_events_path = usb_report.with_name('linkusb.events.jsonl') if physical == USB_BULK else None
        usb_events = []
        event_offset = 0

        def collect_usb_events():
            nonlocal event_offset
            if usb_events_path is None:
                return
            try:
                with usb_events_path.open('rb') as stream:
                    stream.seek(event_offset)
                    for line in stream:
                        if not line.endswith(b'\n'):
                            break
                        event_offset += len(line)
                        try:
                            entry = json.loads(line)
                        except ValueError:
                            continue
                        usb_events.append(entry)
                        self.emit('linkusb_event', directory=str(directory), entry=entry)
            except FileNotFoundError:
                return

        while process.poll() is None:
            if usb_report is not None:
                reading = read_linkusb_telemetry(usb_report)
                if reading is not None and reading != last_usb:
                    self.emit('linkusb', directory=str(directory), telemetry=reading)
                    last_usb = reading
            collect_usb_events()
            cancelled = self.cancel_event.is_set()
            timed_out = time.monotonic() - start > timeout
            if cancelled or timed_out:
                process.terminate()
                try: process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                break
            time.sleep(.05)
        code = process.wait()
        collect_usb_events()
        if usb_events:
            result['linkusb_events'] = usb_events
        for reader in readers: reader.join()
        stdout = paths['stdout'].read_text(errors='replace')
        stderr = paths['stderr'].read_text(errors='replace')
        finals = re.findall(r'T425SIM_FINAL\s+([^\n]+)', stderr)
        statistics = {k: int(v) for k, v in re.findall(r'(\w+)=(-?[0-9]+)', finals[-1])} if finals else {}
        success = code == 0 and not cancelled and not timed_out and '(exit with 0)' in stdout
        if physical != USB_BULK:
            success = success and statistics.get('cpu_error') == 0 and statistics.get('iserver_status') == 0
        if usb_report is not None:
            reading = read_linkusb_telemetry(usb_report)
            if reading is not None:
                result['linkusb'] = reading
            if reading is None or not (reading['bytes_sent'] and reading['bytes_received']):
                success = False
                self.emit('diagnostic', message='A execução não confirmou tráfego físico via LinkUSB.')
        artifacts = []
        if target:
            success = success and target.is_file() and target.stat().st_size > 0
        if stage != 'RUN':
            for path in sorted(cwd.rglob('*')):
                if (path.is_file() and str(path.relative_to(cwd)) not in files_before
                        and path.suffix.lower() in {'.tah', '.lst', '.cah', '.cfb', '.clu', '.btl'}):
                    path.resolve().relative_to(cwd.resolve())
                    artifacts.append({'path': str(path), 'sha256': sha(path), 'bytes': path.stat().st_size})
        if stage == 'ILIST' and success:
            listing = target.read_text(errors='replace')
            success = 'LINKABLE' in listing and 'OCCAM' in listing
        result.update(exit_code=code, natural_exit=code >= 0 and not cancelled and not timed_out,
                      cancelled=cancelled, timeout=timed_out, elapsed_seconds=time.monotonic() - start,
                      cancel_requested_utc=self.cancel_requested_utc,
                      finished_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                      statistics=statistics, artifacts=artifacts, success=bool(success),
                      logs={n: {'path': str(p), 'sha256': sha(p), 'bytes': p.stat().st_size} for n, p in paths.items()})
        atomic_json(directory / 'logs' / (stage + '.result.json'), result)
        # Compiler diagnostics remain verbatim, including source/line details.
        if not success:
            for line in (stdout + '\n' + stderr).splitlines():
                if re.search(r'error|warning|fatal|invalid|syntax|\(\d+\)', line, re.I):
                    self.emit('diagnostic', message=line)
        self.emit('stage_done', result=result)
        self.process = None
        return result

    def clean(self):
        if self.busy: raise ProjectBusy('Pare a execução antes de limpar.')
        lock = self._lock()
        deleted, preserved = [], []
        try:
            root = self.project.build_root.resolve()
            for record in self.project.build_root.glob('*/result.json'):
                result = json.loads(record.read_text())
                for stage in result.get('stages', []):
                    for artifact in stage.get('artifacts', []):
                        path = Path(artifact['path'])
                        path.resolve().relative_to(root)
                        # Even a damaged artifact registry cannot authorize
                        # deletion of source/input types or original tools.
                        if (path.suffix.lower() not in {'.tah', '.lst', '.cah', '.cfb', '.clu', '.btl'}
                                or path.name.upper() in {'OC.BTL', 'ILIST.BTL', 'ILINK.BTL', 'OCCONF.BTL', 'ICOLLECT.BTL'}):
                            if path.exists(): preserved.append(str(path))
                            continue
                        input_manifest = record.parent / 'input-manifest.json'
                        if input_manifest.exists():
                            names = json.loads(input_manifest.read_text()).get('inputs', {})
                            relative = str(path.resolve().relative_to((record.parent / 'work').resolve()))
                            if relative in names:
                                if path.exists(): preserved.append(str(path))
                                continue
                        if path.is_symlink(): raise ValueError('Artefato redirecionado: limpeza recusada.')
                        if path.exists():
                            if sha(path) == artifact['sha256']:
                                path.unlink()
                                deleted.append(str(path))
                            else: preserved.append(str(path))
            self.invalidate()
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()
        self.emit('clean', deleted=deleted, preserved=preserved)
        return {'deleted': deleted, 'preserved_modified_artifacts': preserved,
                'logs_preserved': True, 'sources_libraries_runtime_preserved': True}
